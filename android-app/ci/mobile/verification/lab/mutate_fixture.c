#include <stdio.h>
#include <string.h>
#include <sqlite3.h>
int main(int argc, char **argv) {
    const char *expected="/data/user/0/com.manzilionellm.tvking.lab/app_flutter/tv_king.db";
    if (argc < 2 || argc > 3 || strcmp(argv[1],expected)) return 2;
    if (argc == 3 && strcmp(argv[2], "ts") && strcmp(argv[2], "hls")) return 2;
    sqlite3 *db=NULL;
    if(sqlite3_open_v2(expected,&db,SQLITE_OPEN_READWRITE,NULL)!=SQLITE_OK) return 3;
    sqlite3_busy_timeout(db,5000);
    const char *sql="BEGIN IMMEDIATE;"
      "UPDATE channels SET stream_url=printf('http://127.0.0.1:18751/%s.ts',substr(name,-1)), "
      "logo_url=printf('http://127.0.0.1:18751/logo-%s.png',substr(name,-1)) "
      "WHERE playlist_id=7123 AND name GLOB 'LAB0000[0-7][AB]' AND is_live=1;";
    if (argc == 3 && !strcmp(argv[2], "hls"))
        sql = "BEGIN IMMEDIATE;"
            "UPDATE channels SET stream_url=printf('http://127.0.0.1:18749/%s/live.m3u8?entry=%d',"
            "substr(name,-1), CAST(substr(name,4,5) AS INTEGER)),logo_url=NULL "
            "WHERE playlist_id=7123 AND name GLOB 'LAB0000[0-7][AB]' AND is_live=1;";
    if (sqlite3_exec(db,sql,NULL,NULL,NULL)!=SQLITE_OK || (sqlite3_changes(db)!=2 && sqlite3_changes(db)!=8)) { sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);sqlite3_close(db);return 4; }
    int rc=sqlite3_exec(db,"COMMIT",NULL,NULL,NULL);
    sqlite3_close(db);return rc==SQLITE_OK?0:5;
}
