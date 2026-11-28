#include <stdio.h>
#include <string.h>
#include <sqlite3.h>
int main(int argc,char **argv) {
  sqlite3 *db=NULL; sqlite3_stmt *q=NULL;
  if(argc!=2 || strcmp(argv[1],"/data/user/0/com.manzilionellm.tvking.lab/app_flutter/tv_king.db"))return 2;
  if(sqlite3_open_v2(argv[1],&db,SQLITE_OPEN_READONLY,NULL)!=SQLITE_OK)return 3;
  sqlite3_busy_timeout(db,800);
  if(sqlite3_prepare_v2(db,"SELECT id, started_at, ended_at, file_size_bytes, gallery_pending, substr(file_path,-3),auto_stop_reason FROM recordings ORDER BY id",-1,&q,NULL)!=SQLITE_OK)return 4;
  while(sqlite3_step(q)==SQLITE_ROW){
    const char *suffix=(const char*)sqlite3_column_text(q,5);
    const char *reason=(const char*)sqlite3_column_text(q,6);
    printf("%d,%lld,%lld,%lld,%d,%s,%s\n",sqlite3_column_int(q,0),sqlite3_column_int64(q,1),sqlite3_column_int64(q,2),sqlite3_column_int64(q,3),sqlite3_column_int(q,4),suffix&&!strcmp(suffix,"mp4")?"mp4":"capture",reason?"set":"none");
  }
  sqlite3_finalize(q);sqlite3_close(db);return 0;
}
