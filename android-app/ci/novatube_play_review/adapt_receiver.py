from pathlib import Path
src=Path('SsdpResponder.java')
s=src.read_text().replace('import java.util.Enumeration;', '''import java.util.Enumeration;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.DatagramSocket;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.IOException;''')
a=s.index('    public static void main')
s=s[:a]+'''    // Le descripteur et le service SOAP du double DLNA sont annoncés sur
    // l'interface privée réelle de l'émulateur. Seul cet émulateur y accède.
    private static void relay(Socket input, Socket output) {
        try {
            InputStream from=input.getInputStream();
            OutputStream to=output.getOutputStream();
            byte[] data=new byte[8192];
            int n;
            while((n=from.read(data))!=-1) { to.write(data,0,n); to.flush(); }
            output.shutdownOutput();
        } catch (IOException ignored) {}
    }
    private static void respond(Socket local) {
        try (Socket client=local; Socket fixture=new Socket("127.0.0.1",18999)) {
            client.setSoTimeout(20000);
            fixture.setSoTimeout(20000);
            Thread request = new Thread(() -> relay(client,fixture));
            request.start();
            relay(fixture,client);
        } catch (IOException ignored) {}
    }
    private static void serve(ServerSocket server) {
        try {
            while(true) {
                Socket request = server.accept();
                if (NetworkInterface.getByInetAddress(request.getInetAddress()) == null) {
                    request.close();
                    continue;
                }
                new Thread(() -> respond(request)).start();
            }
        } catch(IOException e) { System.err.println(e.getClass().getName()); }
    }
''' +s[a:]
s=s.replace('        byte[] response =','''        ServerSocket server = new ServerSocket(18998, 12, InetAddress.getByName("0.0.0.0"));
        new Thread(() -> serve(server)).start();
        String pattern =''').replace('+ "LOCATION: " + location + ', '+ "LOCATION: http://__IP__:18998/device.xml" + ').replace(')\\n            .getBytes(StandardCharsets.US_ASCII);',');')
a=s.index('            socket.send(')
s=s[:a]+'''            String ip = packet.getAddress().getHostAddress();
            if (!ip.startsWith("10.0.2.") || NetworkInterface.getByInetAddress(packet.getAddress()) == null) continue;
            try (DatagramSocket answer = new DatagramSocket(new InetSocketAddress(packet.getAddress(),0))) {
                byte[] response = pattern.replace("__IP__",ip).getBytes(StandardCharsets.US_ASCII);
                answer.send(new DatagramPacket(response,response.length,packet.getAddress(),packet.getPort()));
            }
        }
    }
}
'''
s=s.replace(')\n            .getBytes(StandardCharsets.US_ASCII);',');')
assert s.count('__IP__')==2
src.write_text(s)
