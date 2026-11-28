#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc,char **argv){
  if(argc!=4 || strcmp(argv[1],"/data/user/0/com.manzilionellm.tvking.lab/app_flutter/tv_king.db"))return 2;
  sqlite3 *d=0;sqlite3_stmt*q=0;
  if(sqlite3_open_v2(argv[1],&d,SQLITE_OPEN_READWRITE,NULL)!=SQLITE_OK)return 3;
  if(sqlite3_prepare_v2(d,"SELECT count(*) FROM playlists",-1,&q,NULL)!=SQLITE_OK||sqlite3_step(q)!=SQLITE_ROW||sqlite3_column_int(q,0)!=0)return 4;
  sqlite3_finalize(q);
  char *error=0;
  int rc=sqlite3_exec(d,"BEGIN IMMEDIATE;INSERT INTO playlists(id,name,type,xtream_server,xtream_username,xtream_password,xtream_timezone,epg_url,created_at,last_synced_at,channel_count,is_active) VALUES(7123,'7 MOTION CONTROLLED','xtream','http://127.0.0.1:18753','lab','lab','UTC','http://127.0.0.1:18753/xmltv.php?username=lab&password=lab',1795600000000,CAST(strftime('%s','now') AS INTEGER)*1000,2,1);"
  "INSERT INTO channels(playlist_id,external_id,name,category,stream_url,is_live,catchup_supported,catchup_days,epg_channel_id) VALUES(7123,'xtream-1@p7123','LABLIVE','LABGROUP','http://127.0.0.1:18753/lab/lab/1.ts',1,1,2,'LABLIVE'),(7123,'vod-101@p7123','LABMOVIE','Films','http://127.0.0.1:18753/movie/lab/lab/101.mp4',0,0,0,NULL);COMMIT;",NULL,NULL,&error);
  if(rc==SQLITE_OK) {
    sqlite3_int64 a=atoll(argv[2]),b=atoll(argv[3]);
    if(a<1600000000LL||b-a!=600)return 7;
    rc=sqlite3_exec(d,"CREATE TABLE IF NOT EXISTS epg_programs(id INTEGER PRIMARY KEY AUTOINCREMENT,channel_id TEXT NOT NULL,start_time INTEGER NOT NULL,stop_time INTEGER NOT NULL,title TEXT NOT NULL,description TEXT,category TEXT,icon_url TEXT)",NULL,NULL,NULL);
    if(rc==SQLITE_OK)rc=sqlite3_prepare_v2(d,"INSERT INTO epg_programs(channel_id,start_time,stop_time,title) VALUES('xtream-1@p7123',?1,?2,'LABREPLAY'),('xtream-1',?1,?2,'LABREPLAY')",-1,&q,NULL);
    if(rc==SQLITE_OK){sqlite3_bind_int64(q,1,a*1000);sqlite3_bind_int64(q,2,b*1000);rc=sqlite3_step(q)==SQLITE_DONE?SQLITE_OK:8;sqlite3_finalize(q);}
  }
  if(rc!=SQLITE_OK)fprintf(stderr,"synthetic movie SQL failure %d\n",rc);
  sqlite3_free(error);sqlite3_close(d);return rc==SQLITE_OK?0:5;
}
