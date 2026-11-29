/* Isolated backup fixture for player verification after a form-driver failure, never an import result. */
#include <sqlite3.h>
#include <string.h>
#include <stdio.h>
int main(int argc, char **argv) {
    if (argc != 2 || strcmp(argv[1], "/data/user/0/com.manzilionellm.tvking.lab/app_flutter/tv_king.db")) return 2;
    sqlite3 *db = NULL;
    if (sqlite3_open_v2(argv[1], &db, SQLITE_OPEN_READWRITE, NULL) != SQLITE_OK) return 3;
    sqlite3_busy_timeout(db, 6000);
    sqlite3_stmt *check = NULL;
    if (sqlite3_prepare_v2(db,"SELECT COUNT(*) FROM playlists",-1,&check,NULL) != SQLITE_OK || sqlite3_step(check)!=SQLITE_ROW || sqlite3_column_int(check,0)!=0) return 4;
    sqlite3_finalize(check);
    const char *sql="BEGIN IMMEDIATE;"
      "INSERT INTO playlists(id,name,type,m3u_url,channel_count,created_at,last_synced_at,is_active) VALUES(7123,'7 MOTION CAPTIONS','m3u','http://127.0.0.1:18753/lab.m3u',3,1795600000000,CAST(strftime('%s','now') AS INTEGER)*1000,1);"
      "INSERT INTO channels(playlist_id,external_id,name,category,stream_url,is_live) VALUES(7123,'subtitle-live@p7123','LAB00000A','LABGROUP000','http://127.0.0.1:18749/A/live.m3u8?entry=0',1),"
      "(7123,'subtitle-live-b@p7123','LAB00001B','LABGROUP000','http://127.0.0.1:18749/B/live.m3u8?entry=1',1),"
      "(7123,'subtitle-vod@p7123','LABMOVIE','Movies LAB','http://127.0.0.1:18753/movie/lab/lab/101.mp4',0);"
      "UPDATE channels SET logo_url='http://127.0.0.1:18753/fixture-cover.png' WHERE playlist_id=7123 AND external_id='subtitle-vod@p7123';COMMIT;";
    char *error=NULL;int rc=sqlite3_exec(db,sql,NULL,NULL,&error);
    if (rc!=SQLITE_OK) fprintf(stderr,"Controlled fixture: %s\n",error?error:"sqlite error");
    sqlite3_free(error);sqlite3_close(db);return rc==SQLITE_OK?0:5;
}
