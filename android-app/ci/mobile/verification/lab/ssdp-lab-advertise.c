/* LAB-only unicast SSDP advertisements to the signed app's own UDP listeners.
 * Intentionally bypasses virtual Wi-Fi multicast delivery. The APK still parses the
 * advertisement, retrieves the real descriptor, issues AVTransport SOAP and hands off media.
 * No system services, non-loopback destinations or other UIDs are targeted. */
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
int main(int argc,char **argv) {
    unsigned uid;char address[64];
    if(argc!=3 || sscanf(argv[1],"%u",&uid)!=1 || uid<10000 || uid>99999 ||
        (strcmp(argv[2],"127.0.0.1") && strcmp(argv[2],"10.0.2.2")))return 2;
    snprintf(address,sizeof(address),"http://%s:18751/device.xml",argv[2]);
    char response[600];snprintf(response,sizeof(response),"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=10\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\nUSN: uuid:sevenmotion-local-lab::urn:schemas-upnp-org:device:MediaRenderer:1\r\nLOCATION: %s\r\n\r\n",address);
    int fd=socket(AF_INET,SOCK_DGRAM,0);
    if(fd<0)return 3;
    unsigned cycles=0;
    for(;;) {
        FILE *p=fopen("/proc/net/udp","r");if(!p)return 4;
        char line[768];unsigned delivered=0;
        while(fgets(line,sizeof(line),p)) {
            unsigned local_addr,port,peer_addr,peer_port,state,owner;
            if(sscanf(line," %*u: %x:%x %x:%x %x %*s %*s %*s %u",
               &local_addr,&port,&peer_addr,&peer_port,&state,&owner)!=6)continue;
            if(uid!=owner || local_addr!=0 || port<32768 || peer_port || peer_addr || state!=7)continue;
            struct sockaddr_in to={.sin_family=AF_INET,.sin_port=htons(port),.sin_addr={htonl(INADDR_LOOPBACK)}};
            if(sendto(fd,response,strlen(response),0,(struct sockaddr*)&to,sizeof(to))>0)delivered++;
        }
        fclose(p);
        if(delivered && cycles%4==0){printf("advertisements=%u\n",delivered);fflush(stdout);}
        cycles++;usleep(250000);
    }
}
