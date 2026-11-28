#include <sqlite3.h>
#include <stdlib.h>
#include <stdio.h>
int main(int argc,char **argv) {
  sqlite3 *db=0;sqlite3_stmt *s=0;
  if(argc!=3 || sqlite3_open_v2(argv[1],&db,SQLITE_OPEN_READONLY,0)!=SQLITE_OK) return 2;
  const char *q="SELECT count(*),sum(name='SEVEN-OWN'),sum(name='SEVEN-42-0'),sum(name=('SEVEN-42-'||?)) FROM channels";
  if(sqlite3_prepare_v2(db,q,-1,&s,0)!=SQLITE_OK) return 3;
  sqlite3_bind_int(s,1,atoi(argv[2])-1);
  if(sqlite3_step(s)!=SQLITE_ROW)return 4;
  printf("%d,%d,%d,%d\n",sqlite3_column_int(s,0),sqlite3_column_int(s,1),sqlite3_column_int(s,2),sqlite3_column_int(s,3));
  sqlite3_finalize(s);sqlite3_close(db);return 0;
}
