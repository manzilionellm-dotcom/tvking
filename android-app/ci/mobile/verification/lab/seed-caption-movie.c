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
      "INSERT INTO playlists(id,name,type,m3u_url,channel_count,created_at,last_synced_at,is_active) VALUES(7123,'7 MOTION CAPTIONS','m3u','http://127.0.0.1:18753/lab.m3u',23,1795600000000,CAST(strftime('%s','now') AS INTEGER)*1000,1);"
      "INSERT INTO channels(playlist_id,external_id,name,category,stream_url,is_live) VALUES(7123,'subtitle-live@p7123','LAB00000A','LABGROUP000','http://127.0.0.1:18749/A/live.m3u8?entry=0',1),"
      "(7123,'subtitle-live-b@p7123','LAB00001B','LABGROUP000','http://127.0.0.1:18749/B/live.m3u8?entry=1',1),"
      "(7123,'subtitle-vod@p7123','LABMOVIE','Movies LAB','http://127.0.0.1:18753/movie/lab/lab/101.mp4',0),"
      "(7123,'bench0','ALPHA','Movies Group 00','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=0',0),(7123,'bench1','BRAVO','Movies Group 01','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=1',0),(7123,'bench2','CHARLIE','Movies Group 02','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=2',0),(7123,'bench3','DELTA','Movies Group 03','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=3',0),(7123,'bench4','ECHO','Movies Group 04','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=4',0),(7123,'bench5','FOXTROT','Movies Group 05','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=5',0),(7123,'bench6','GOLF','Movies Group 06','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=6',0),(7123,'bench7','HOTEL','Movies Group 07','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=7',0),(7123,'bench8','INDIA','Movies Group 08','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=8',0),(7123,'bench9','JULIET','Movies Group 09','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=9',0),(7123,'bench10','KILO','Movies Group 10','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=10',0),(7123,'bench11','LIMA','Movies Group 11','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=11',0),(7123,'bench12','MIKE','Movies Group 12','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=12',0),(7123,'bench13','NOVEMBER','Movies Group 13','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=13',0),(7123,'bench14','OSCAR','Movies Group 14','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=14',0),(7123,'bench15','PAPA','Movies Group 15','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=15',0),(7123,'bench16','QUEBEC','Movies Group 16','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=16',0),(7123,'bench17','ROMEO','Movies Group 17','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=17',0),(7123,'bench18','SIERRA','Movies Group 18','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=18',0),(7123,'bench19','TANGO','Movies Group 19','http://127.0.0.1:18753/movie/lab/lab/101.mp4?movie=19',0);COMMIT;";
    char *error=NULL;int rc=sqlite3_exec(db,sql,NULL,NULL,&error);
    if (rc!=SQLITE_OK) fprintf(stderr,"Controlled fixture: %s\n",error?error:"sqlite error");
    sqlite3_free(error);sqlite3_close(db);return rc==SQLITE_OK?0:5;
}
