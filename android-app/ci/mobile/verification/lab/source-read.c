#include <sqlite3.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <sys/time.h>
#include <unistd.h>
/* Only report identities belonging to this disposable two-source fixture. */
int main(int argc, char **argv) {
  /* Sonde séparée sur l'AVD : port et chemin limités à ce fournisseur synthétique. */
  if (argc == 2 && strcmp(argv[1], "--fixture-health") == 0) {
    const char request[] = "GET /health HTTP/1.0\r\nHost: localhost\r\n\r\n";
    char response[192] = {0};
    struct sockaddr_in address = {.sin_family=AF_INET, .sin_port=htons(18876),
                                  .sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    struct timeval timeout = {.tv_sec=4};
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return 4;
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    int ok = connect(fd, (struct sockaddr *)&address, sizeof(address)) == 0 &&
             write(fd, request, sizeof(request)-1) == sizeof(request)-1 &&
             read(fd, response, sizeof(response)-1) > 0 && strstr(response, " 200 OK") != NULL;
    close(fd);
    if (ok) puts("fixture-200");
    return ok ? 0 : 5;
  }
  sqlite3 *db = NULL;
  sqlite3_stmt *st = NULL;
  if (argc != 2 || sqlite3_open_v2(argv[1], &db, SQLITE_OPEN_READONLY, NULL) != SQLITE_OK) return 2;
  const char *query =
      "SELECT p.id, p.m3u_url, c.stream_url, "
      "(SELECT count(*) FROM favorites_scoped f WHERE f.channel_id=c.external_id) "
      "FROM channels c JOIN playlists p ON p.id=c.playlist_id "
      "WHERE p.m3u_url LIKE 'http://127.0.0.1:18876/%.m3u' ORDER BY p.id,c.local_id";
  if (sqlite3_prepare_v2(db,query,-1,&st,NULL)!=SQLITE_OK) return 3;
  while (sqlite3_step(st)==SQLITE_ROW) printf("%d %s %s %d\n",sqlite3_column_int(st,0),sqlite3_column_text(st,1),sqlite3_column_text(st,2),sqlite3_column_int(st,3));
  sqlite3_finalize(st);
  sqlite3_close(db);
  return 0;
}
