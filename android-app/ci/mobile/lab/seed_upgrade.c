/* Jeu de données réservé à l'émulateur jetable, sur le schéma créé par l'ancien APK. */
#include <sqlite3.h>
#include <stdio.h>
#include <string.h>
static int count(void *ignored, int n, char **v, char **names) {
    if(n==3) printf("%s,%s,%s\n",v[0],v[1],v[2]);
    return 0;
}
int main(int argc, char **argv) {
    if(argc!=3 || (strcmp(argv[1],"seed") && strcmp(argv[1],"verify"))) return 1;
    sqlite3 *db=0;
    if(sqlite3_open_v2(argv[2],&db,SQLITE_OPEN_READWRITE,0)!=SQLITE_OK) return 2;
    sqlite3_busy_timeout(db,5000);
    if(!strcmp(argv[1],"seed")) {
        const char *q="BEGIN IMMEDIATE;"
        "INSERT INTO playlists(id,name,type,m3u_url,created_at,channel_count,is_active) VALUES("
        "97421,'Fixture sept','m3u','http://127.0.0.1:18749/catalog/8.m3u',1,1,1);"
        "INSERT INTO channels(playlist_id,external_id,name,category,stream_url,is_live) VALUES("
        "97421,'lab.upgrade@p97421','Fixture Seven A','Fixture Group','http://127.0.0.1:18749/A/live.m3u8',1);"
        "INSERT INTO favorites_scoped(scope,channel_id) VALUES('default','lab.upgrade@p97421');COMMIT;";
        if(sqlite3_exec(db,q,0,0,0)!=SQLITE_OK) { sqlite3_close(db); return 3; }
    }
    const char *verify="SELECT (SELECT count(*) FROM playlists WHERE id=97421 AND name='Fixture sept'),"
    "(SELECT count(*) FROM channels WHERE playlist_id=97421 AND external_id='lab.upgrade@p97421'),"
    "(SELECT count(*) FROM favorites_scoped WHERE channel_id='lab.upgrade@p97421' AND scope='default')";
    int result=sqlite3_exec(db,verify,count,0,0);
    sqlite3_close(db);
    return result!=SQLITE_OK;
}
