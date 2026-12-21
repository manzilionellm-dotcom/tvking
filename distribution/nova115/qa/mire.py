"""Mire locale pour l'essai du DVR. N'écoute que sur la boucle locale."""
import argparse, csv, functools, os, signal, subprocess, tempfile, time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

def start():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8080)
    ap.add_argument('--log', default='http.csv')
    args=ap.parse_args()
    port=args.port
    log=Path(args.log)
    log.parent.mkdir(parents=True,exist_ok=True)
    log.write_text('unix,method,path,status,size\n')
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self,*args): pass
        def log_request(self,code='-',size='-'):
            with log.open('a') as f:
                csv.writer(f).writerow([round(time.time(),3),self.command,urlsplit(self.path).path,code,size])
        def copyfile(self,source,outputfile):
            try: super().copyfile(source,outputfile)
            except (ConnectionResetError,BrokenPipeError): pass
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        playlist = root/'n.m3u'
        playlist.write_text('#EXTM3U\n#EXTINF:-1 tvg-id="lab01" group-title="DEMO",MIRE TEST\nhttp://127.0.0.1:%d/tv.m3u8\n'%port)
        with ThreadingHTTPServer(('127.0.0.1',port),functools.partial(Handler,directory=work)) as server:
            cmd = ['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y',
                   '-re','-f','lavfi','-i','testsrc2=size=480x270:rate=15',
                   '-f','lavfi','-i','sine=frequency=440:sample_rate=44100',
                   '-c:v','libx264','-preset','ultrafast','-threads','1','-pix_fmt','yuv420p',
                   '-profile:v','baseline','-crf','27','-g','30','-keyint_min','30','-sc_threshold','0',
                   '-c:a','aac','-b:a','64k','-ac','2','-f','hls','-hls_time','2','-hls_list_size','9',
                   '-hls_flags','delete_segments+independent_segments+temp_file',
                   '-hls_delete_threshold','20','-hls_segment_filename',str(root/'m%07d.ts'),str(root/'tv.m3u8')]
            proc=subprocess.Popen(cmd)
            def stop(*args):
                raise SystemExit
            signal.signal(signal.SIGTERM,stop)
            try:
                for _ in range(120):
                    if (root/'tv.m3u8').exists(): break
                    if proc.poll() is not None: raise RuntimeError('ffmpeg')
                    time.sleep(.25)
                else: raise TimeoutError('HLS')
                print('http://127.0.0.1:%s/n.m3u'%port,flush=True)
                server.serve_forever()
            finally:
                proc.terminate()
                proc.wait(timeout=10)

if __name__=='__main__': start()
