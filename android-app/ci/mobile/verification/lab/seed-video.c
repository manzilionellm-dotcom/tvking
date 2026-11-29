/* Two known media channels; only a disposable catalogue created by the lab can be seeded. */
#include <sqlite3.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
int main(int argc,char **argv) {
    if(argc!=3) return 2;
    if(strcmp(argv[1],"/data/user/0/com.manzilionellm.tvking/app_flutter/tv_king.db") &&
       strcmp(argv[1],"/data/user/0/com.manzilionellm.tvking.lab/app_flutter/tv_king.db")) return 3;
    int count=atoi(argv[2]); if(count!=2 && count!=8 && count!=6000) return 4;
    sqlite3 *db=0;
    if(sqlite3_open_v2(argv[1],&db,SQLITE_OPEN_READWRITE,0)!=SQLITE_OK) return 5;
    sqlite3_busy_timeout(db,5000);
    sqlite3_stmt *guard=0;
    if(sqlite3_prepare_v2(db,"SELECT COUNT(*) FROM playlists",-1,&guard,0)!=SQLITE_OK ||
       sqlite3_step(guard)!=SQLITE_ROW || sqlite3_column_int(guard,0)!=0) return 6;
    sqlite3_finalize(guard);
    char *sql=sqlite3_mprintf(
      "BEGIN IMMEDIATE;INSERT INTO playlists(id,name,type,m3u_url,epg_url,channel_count,created_at,last_synced_at,is_active) VALUES(7123,'7 MOTION LAB','m3u','http://127.0.0.1:18749/catalog/%d.m3u','http://127.0.0.1:18749/guide.xml',%d,1795600000000,CAST(strftime('%%s','now') AS INTEGER)*1000,1);"
      "WITH RECURSIVE nums(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM nums WHERE i+1<%d) "
      "INSERT INTO channels(playlist_id,external_id,name,category,stream_url,logo_url,is_live,epg_channel_id) "
      "SELECT 7123,printf('LAB%%05d@p7123',i),"
      "CASE WHEN i<5000 THEN printf('LAB%%05d%%s',i,CASE WHEN i%%2=0 THEN 'A' ELSE 'B' END) ELSE printf('Lab Film %%04d',i-5000) END,"
      "CASE WHEN i<5000 THEN printf('LABGROUP%%03d',i/35) ELSE printf('Movies LAB%%03d',(i-5000)/30) END,"
      "CASE WHEN i<5000 THEN printf('http://127.0.0.1:18749/%%s/live.m3u8?entry=%%d',CASE WHEN i%%2=0 THEN 'A' ELSE 'B' END,i) "
      "ELSE printf('http://127.0.0.1:18749/movie/%%s.mp4',CASE WHEN i%%2=0 THEN 'A' ELSE 'B' END) END,"
      "CASE WHEN %d=8 THEN printf('http://127.0.0.1:18749/mark-art-%%s.png',CASE WHEN i%%2=0 THEN 'A' ELSE 'B' END) ELSE printf('http://127.0.0.1:18749/logo/%%d.png',i) END,CASE WHEN i<5000 THEN 1 ELSE 0 END,printf('LAB%%05d',i) FROM nums;COMMIT;",
      count,count,count,count);
    char *error=0; int rc=sqlite3_exec(db,sql,0,0,&error);
    if(rc!=SQLITE_OK && error) fprintf(stderr,"Fixture SQL: %s\n",error);
    sqlite3_free(error);sqlite3_free(sql);sqlite3_close(db);return rc==SQLITE_OK?0:7;
}
