/* Test renderer. Accept only SSDP discovery arriving on the emulator's loopback. */
#include <arpa/inet.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int main(void) {
    const char response[] = "HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=10\r\n"
        "ST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n"
        "USN: uuid:sevenmotion-local-lab::urn:schemas-upnp-org:device:MediaRenderer:1\r\n"
        "LOCATION: http://127.0.0.1:18751/device.xml\r\n\r\n";
    const int sock = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in local = {.sin_family=AF_INET,.sin_port=htons(18750),.sin_addr={htonl(INADDR_LOOPBACK)}};
    if (sock < 0 || bind(sock,(struct sockaddr *)&local,sizeof(local)) != 0) return 1;
    for (;;) {
        char request[2048] = {0};
        struct sockaddr_in peer = {0};
        socklen_t len = sizeof(peer);
        ssize_t count = recvfrom(sock,request,sizeof(request)-1,0,(struct sockaddr *)&peer,&len);
        if (count < 1) return 2;
        if (strncmp(request,"M-SEARCH ",9) || !strstr(request,"ssdp:discover") || strstr(request,"roku:ecp")) continue;
        sendto(sock,response,sizeof(response)-1,0,(struct sockaddr *)&peer,len);
    }
}
