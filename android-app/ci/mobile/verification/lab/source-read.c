#include <sqlite3.h>
#include <stdio.h>
/* Only report identities belonging to this disposable two-source fixture. */
int main(int argc, char **argv) {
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
