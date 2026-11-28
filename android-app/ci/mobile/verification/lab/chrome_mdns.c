/* Only in a disposable Android test emulator; no hardware receiver identity or authentication. */
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <sys/socket.h>
int main(int argc,char **argv) {
    if(argc!=3)return 2;
    unsigned uid=0;if(sscanf(argv[1],"%u",&uid)!=1||uid<10000||uid>99999)return 3;
    FILE *pkt=fopen(argv[2],"rb");if(!pkt)return 4;
    unsigned char data[1200];size_t len=fread(data,1,sizeof(data),pkt);fclose(pkt);
    if(len<40||len>1150)return 5;
    int sock=socket(AF_INET,SOCK_DGRAM,0);if(sock<0)return 6;
    struct sockaddr_in loop={.sin_family=AF_INET,.sin_port=htons(5353),.sin_addr={htonl(INADDR_LOOPBACK)}};
    unsigned count=0;
    for(;;) {
        FILE *tab=fopen("/proc/net/udp","r");if(!tab)return 7;char line[768];int seen=0;
        while(fgets(line,sizeof(line),tab)) {
            unsigned address,port,peer,peer_port,state,owner;
            if(sscanf(line," %*u: %x:%x %x:%x %x %*s %*s %*s %u",&address,&port,&peer,&peer_port,&state,&owner)==6
                && owner==uid && port==5353 && peer_port==0 && state==7){seen=1;break;}
        }
        fclose(tab);
        if(seen&&sendto(sock,data,len,0,(struct sockaddr*)&loop,sizeof(loop))>0&&++count%4==0){printf("fixture=%u\n",count);fflush(stdout);}
        usleep(200000);
    }
}
