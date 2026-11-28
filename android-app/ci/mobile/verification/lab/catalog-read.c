/* Read-only observer of the synthetic catalogue on a disposable Android emulator. */
#include <sqlite3.h>
#include <stdio.h>
int main(int argc,char **argv) {
    sqlite3 *db=0;
    sqlite3_stmt *q=0;
    if(argc!=2) return 2;
    if(sqlite3_open_v2(argv[1],&db,SQLITE_OPEN_READONLY,0)!=SQLITE_OK) return 3;
    sqlite3_busy_timeout(db,1500);
    const char *sql="SELECT (SELECT COUNT(*) FROM channels),(SELECT COALESCE(SUM(channel_count),0) FROM playlists)";
    if(sqlite3_prepare_v2(db,sql,-1,&q,0)!=SQLITE_OK) return 4;
    int rc=sqlite3_step(q);
    if(rc==SQLITE_ROW) printf("%d,%d\n",sqlite3_column_int(q,0),sqlite3_column_int(q,1));
    sqlite3_finalize(q); sqlite3_close(db);
    return rc!=SQLITE_ROW;
}
