/* The QA AVD routes this single SSDP group over loopback only. No external discovery. */
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
int main(int argc, char **argv) {
    if(argc!=3 || (strcmp(argv[1],"listen")&&strcmp(argv[1],"probe")) ||
       (strcmp(argv[2],"127.0.0.1")&&strcmp(argv[2],"10.0.2.2")))return 2;
    int fd=socket(AF_INET,SOCK_DGRAM,0),one=1;
    if(fd<0)return 3;
    struct in_addr loop,multicast;
    inet_pton(AF_INET,"127.0.0.1",&loop);inet_pton(AF_INET,"239.255.255.250",&multicast);
    struct sockaddr_in group={.sin_family=AF_INET,.sin_port=htons(1900),.sin_addr=multicast};
    char buffer[2050]={0};
    if(!strcmp(argv[1],"probe")){
        struct timeval wait={.tv_sec=3};unsigned char ttl=0;
        if(setsockopt(fd,IPPROTO_IP,IP_MULTICAST_IF,&loop,sizeof(loop))||setsockopt(fd,IPPROTO_IP,IP_MULTICAST_TTL,&ttl,sizeof(ttl))||
           setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&wait,sizeof(wait)))return 4;
        const char probe[]="M-SEARCH * HTTP/1.1\r\nMAN: \"ssdp:discover\"\r\nX-Seven-Canary: 1\r\n\r\n";
        if(sendto(fd,probe,sizeof(probe)-1,0,(void*)&group,sizeof(group))<0)return 5;
        int received=recv(fd,buffer,sizeof(buffer)-1,0);
        return received>0&&strstr(buffer,"200 OK")?0:6;
    }
    setsockopt(fd,SOL_SOCKET,SO_REUSEADDR,&one,sizeof(one));
    struct sockaddr_in local={.sin_family=AF_INET,.sin_port=htons(1900),.sin_addr={htonl(INADDR_ANY)}};
    if(bind(fd,(void*)&local,sizeof(local)))return 7;
    struct ip_mreq membership={.imr_multiaddr=multicast,.imr_interface=loop};
    if(setsockopt(fd,IPPROTO_IP,IP_ADD_MEMBERSHIP,&membership,sizeof(membership)))return 8;
    setvbuf(stdout,NULL,_IOLBF,0);puts("ready");
    char reply[512];int length=snprintf(reply,sizeof(reply),"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=10\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\nUSN: uuid:sevenmotion-local-lab::urn:schemas-upnp-org:device:MediaRenderer:1\r\nLOCATION: http://%s:18751/device.xml\r\n\r\n",argv[2]);
    for(;;){
        struct sockaddr_in peer; socklen_t len=sizeof(peer);
        int n=recvfrom(fd,buffer,sizeof(buffer)-1,0,(void*)&peer,&len);
        if(n<=0)continue;
        buffer[n]=0;
        if(peer.sin_addr.s_addr!=loop.s_addr||strncmp(buffer,"M-SEARCH ",9)||!strstr(buffer,"ssdp:discover")||strstr(buffer,"roku:ecp"))continue;
        if(sendto(fd,reply,length,0,(void*)&peer,len)==length)
            puts(strstr(buffer,"X-Seven-Canary: 1")?"canary":"application-search");
    }
}
