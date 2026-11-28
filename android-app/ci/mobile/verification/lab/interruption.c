/* Terminate only the isolated test app when FFmpeg first opens its staging file. */
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <unistd.h>
int main(int argc,char **argv) {
    if (argc!=3) return 2;
    const int pid=atoi(argv[1]);
    if(pid<2) return 3;
    char path[80],name[128]={0},buf[8192];
    snprintf(path,sizeof(path),"/proc/%d/cmdline",pid);
    int file=open(path,O_RDONLY);
    if(file<0 || read(file,name,sizeof(name)-1)<=0 || strcmp(name,"com.manzilionellm.tvking.lab")) return 4;
    close(file);
    int fd=inotify_init1(IN_CLOEXEC);
    if(fd<0 || inotify_add_watch(fd,argv[2],IN_CREATE|IN_MOVED_TO)<0) return 5;
    puts("armed");fflush(stdout);
    struct pollfd watch={fd,POLLIN,0};
    while (poll(&watch,1,30000)>0) {
        const int n=read(fd,buf,sizeof(buf));
        for(int pos=0;pos<n;) {
            struct inotify_event *event=(void*)(buf+pos);
            size_t len=event->len?strlen(event->name):0;
            if(len>=8 && !strcmp(event->name+len-8,".partial")) {
                if(kill(pid,SIGKILL)!=0) return 6;
                puts("interrupted-on-staging-create");return 0;
            }
            pos+=sizeof(*event)+event->len;
        }
    }
    return 7;
}
