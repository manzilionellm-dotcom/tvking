/* Only a blank disposable 7 MOTION LAB SQLite database and the in-process loopback renderer. */
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
    if (argc != 3 || strcmp(argv[1], "/data/user/0/com.manzilionellm.tvking.lab/app_flutter/tv_king.db") || strcmp(argv[2], "8")) return 2;
    sqlite3 *db = NULL; sqlite3_stmt *guard = NULL;
    if (sqlite3_open_v2(argv[1], &db, SQLITE_OPEN_READWRITE, NULL) != SQLITE_OK) return 3;
    sqlite3_busy_timeout(db, 4000);
    if (sqlite3_prepare_v2(db, "SELECT COUNT(*) FROM channels", -1, &guard, NULL) != SQLITE_OK || sqlite3_step(guard) != SQLITE_ROW || sqlite3_column_int(guard,0) != 0) return 4;
    sqlite3_finalize(guard);
    const char *sql =
        "BEGIN IMMEDIATE;"
        "INSERT INTO playlists(id,name,type,m3u_url,channel_count,created_at,last_synced_at,is_active) VALUES"
        "(7123,'7 MOTION LAB','m3u','http://127.0.0.1:18751/catalog.m3u',8,1795600000000,CAST(strftime('%s','now') AS INTEGER)*1000,1);"
        "WITH RECURSIVE nums(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM nums WHERE i<7) "
        "INSERT INTO channels(playlist_id,external_id,name,category,stream_url,logo_url,is_live,epg_channel_id) "
        "SELECT 7123,printf('LAB%05d@p7123',i),CASE WHEN i=7 THEN 'LABMOVIE' ELSE printf('LAB%05d%s',i,CASE WHEN i%2=0 THEN 'A' ELSE 'B' END) END,"
        "CASE WHEN i=7 THEN 'Films' ELSE 'LABGROUP000' END,"
        "CASE WHEN i=7 THEN 'http://127.0.0.1:18751/A.mp4' ELSE printf('http://127.0.0.1:18751/%s.ts',CASE WHEN i%2=0 THEN 'A' ELSE 'B' END) END,"
        "CASE WHEN i=7 THEN 'http://127.0.0.1:18751/logo-movie.png' WHEN i%2=0 THEN 'http://127.0.0.1:18751/logo-A.png' ELSE 'http://127.0.0.1:18751/logo-B.png' END,"
        "CASE WHEN i=7 THEN 0 ELSE 1 END,printf('LAB%05d',i) FROM nums;COMMIT;";
    char *error = NULL; int rc = sqlite3_exec(db,sql,NULL,NULL,&error);
    if (rc != SQLITE_OK) fprintf(stderr,"fixture SQLite error %d\n",rc);
    sqlite3_free(error); sqlite3_close(db);
    return rc == SQLITE_OK ? 0 : 5;
}
