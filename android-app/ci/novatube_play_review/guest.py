from pathlib import Path
src=Path('SsdpResponder.java')
s=src.read_text()
a=s.index('    public static void main')
s=s[:a]+r'''    // La lecture part du récepteur DLNA Android. FFmpeg ne fait que
    // décoder les octets obtenus par ce récepteur de test sur l'émulateur.
    private static void media(Socket input) {
        try (Socket decoder = input) {
            decoder.setSoTimeout(10000);
            java.io.BufferedReader request = new java.io.BufferedReader(new java.io.InputStreamReader(
                    decoder.getInputStream(),StandardCharsets.US_ASCII));
            String line=request.readLine();
            if (line==null || !line.startsWith("GET /")) return;
            String[] parts=line.split(" ")[1].split("/",5);
            if(parts.length!=5 || !parts[4].matches("relay/[a-zA-Z0-9._~-]+")) return;
            if(!parts[1].matches("10[.]0[.]2[.](15|16)") || !parts[2].matches("10[.]0[.]2[.](15|16)"))return;
            int port=Integer.parseInt(parts[3]);
            if (port<1024 || port>65535 || port==18997 || port==18998 || port==18999) return;
            InetAddress renderer=InetAddress.getByName(parts[1]);
            InetAddress phone=InetAddress.getByName(parts[2]);
            if(NetworkInterface.getByInetAddress(renderer)==null || NetworkInterface.getByInetAddress(phone)==null) return;
            for (int i=0;i<60;i++) {
                String header=request.readLine();
                if (header==null) return;
                if (header.isEmpty()) break;
            }
            try (Socket video = new Socket(phone,port,renderer,0)) {
                String get="GET /"+parts[4]+" HTTP/1.1\r\nHost: "+parts[2]+":"+port+
                     "\r\nUser-Agent: NovaTube-QA-DLNA\r\nAccept: */*\r\nConnection: close\r\n\r\n";
                video.setSoTimeout(30000);
                video.getOutputStream().write(get.getBytes(StandardCharsets.US_ASCII));
                video.getOutputStream().flush();
                System.out.println("DLNA test started, renderer="+renderer.getHostAddress());
                relay(video,decoder);
            }
        } catch(Exception e) { System.err.println(e.getClass().getName()); }
    }
    private static void mediaLoop(ServerSocket decoder) {
        try {
            while(true) {
                Socket local=decoder.accept();
                new Thread(() -> media(local)).start();
            }
        } catch(IOException e) { System.err.println(e.getClass().getName()); }
    }
''' +s[a:]
s=s.replace('        ServerSocket server =', '''        ServerSocket decoder = new ServerSocket(18997, 4, InetAddress.getByName("127.0.0.1"));
        new Thread(() -> mediaLoop(decoder)).start();
        ServerSocket server =''')
src.write_text(s)
p=Path('dlna_receiver.py')
s=p.read_text()
s=s.replace("                if action == 'GetProtocolInfo':", """                if action == 'SetAVTransportURI':
                    receiver.renderer_address = host.split(':')[0]
                if action == 'GetProtocolInfo':""")
s=s.replace("            self.redirect_port(url.port)", """            assert self.transport=='adb' and self.renderer_address in ('10.0.2.15','10.0.2.16')
            self.redirect_port(18997)
            url=url._replace(path=f'/{self.renderer_address}/{url.hostname}/{url.port}'+url.path)""")
s=s.replace("self.event('decoder_ended', returncode=process.returncode, frames=self.frame)","""self.event('decoder_ended', returncode=process.returncode, frames=self.frame)
                    import re
                    with (self.out/'decoder-report.txt').open('a') as log:
                        log.write(re.sub(r'http[^\\s]+|/relay/[^\\s]+','[local]',Path(errors.name).read_text(errors='replace')[-1000:]))""")
assert s.count('self.redirect_port(18997)')==1
compile(s,str(p),'exec')
p.write_text(s)
