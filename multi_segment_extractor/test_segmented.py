import functools, http.server, json, subprocess, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from engine import Job, extract, tool, candidate_formats

class SegmentedTests(unittest.TestCase):
    def test_select_direct_first(self):
        video={'format_id':'d','protocol':'https','url':'https://example.com/v','ext':'mp4','vcodec':'h264','acodec':'none','height':720}
        audio={'format_id':'a','protocol':'https','url':'https://example.com/a','ext':'m4a','vcodec':'none','acodec':'aac'}
        hls={**video,'format_id':'h','protocol':'m3u8_native','height':1080,'acodec':'aac'}
        pairs=candidate_formats({'formats':[video,audio,hls]})
        self.assertEqual([f['format_id'] for f in pairs[0]],['d','a']); self.assertIn([hls],pairs)
    def test_hls_dash_and_fallback(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); src=root/'source.mp4'
            subprocess.run([tool('ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=25:duration=24','-f','lavfi','-i','sine=frequency=440:duration=24','-c:v','libx264','-preset','ultrafast','-g','50','-sc_threshold','0','-threads','2','-c:a','aac',str(src)],check=True)
            for kind in ('ts','fmp4'):
                folder=root/kind; folder.mkdir()
                subprocess.run([tool('ffmpeg'),'-v','error','-i',str(src),'-c','copy','-f','hls','-hls_time','2','-hls_list_size','0','-hls_playlist_type','vod','-hls_segment_type',('mpegts' if kind=='ts' else kind),str(folder/'media.m3u8')],check=True)
            scan=root/'scan.json'; scan.write_text(json.dumps({'state':'review','source_sha256':'0'*64,'duration_ms':24000,'ranges':[{'start_ms':6000,'end_ms':9000},{'start_ms':8000,'end_ms':11000}]}))
            class Handler(http.server.SimpleHTTPRequestHandler):
                def log_message(self,*a):pass
                def copyfile(self,source,outputfile):
                    try: super().copyfile(source,outputfile)
                    except (BrokenPipeError,ConnectionResetError): pass
            srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=t)); thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start(); base=f'http://127.0.0.1:{srv.server_port}/'
            try:
                common={'ext':'mp4','vcodec':'h264','acodec':'aac','width':320,'height':180}
                bad={**common,'format_id':'bad','protocol':'https','url':base+'source.mp4'} # ordinary HTTP server ignores Range
                for kind in ('ts','fmp4','dash'):
                    if kind=='dash':
                        fragments=[{'url':base+'fmp4/init.mp4'}]+[{'url':base+'fmp4/'+p.name,'duration':2} for p in sorted((root/'fmp4').glob('*.m4s'),key=lambda x:int(x.stem.replace('media','')))]; f={**common,'format_id':'dash','protocol':'http_dash_segments','fragments':fragments,'url':base+'fmp4/media.m3u8'}
                    else: f={**common,'format_id':kind,'protocol':'m3u8_native','url':base+kind+'/media.m3u8'}
                    with patch('engine.youtube_metadata',return_value=({'duration':24,'formats':[f,bad]},[bad])):
                        r,folder=extract(Job(), 'https://www.youtube.com/watch?v=example',scan,root/'out','youtube',2)
                    self.assertEqual(r['status'],'completed',r); self.assertEqual(r['stream_selection_attempts'][0]['status'],'rejected'); self.assertEqual(r['streams'][0]['selected_media_segments'],3);self.assertEqual(r['streams'][0]['total_media_segments'],12); self.assertEqual(r['streams'][0]['cached_objects'],3 if kind=='ts' else 4); self.assertIsNone(r['estimated_payload_saving_percent']); self.assertEqual(len(list(folder.glob('*.mp4'))),2)
                    print('SEGMENTED_REPORT',kind,json.dumps(r['streams']))
                    # verify first decoded frame matches requested source time to within a small color tolerance
                    for c in r['clips']:
                        def frame(path,ss):return subprocess.check_output([tool('ffmpeg'),'-v','error','-ss',str(ss),'-i',str(path),'-frames:v','1','-vf','scale=32:18','-pix_fmt','rgb24','-f','rawvideo','-'])
                        a=frame(src,c['start_ms']/1000); b=frame(folder/c['name'],0); self.assertEqual(len(a),len(b)); self.assertLess(sum(abs(x-y) for x,y in zip(a,b))/len(a),12,(kind,c))
                    original=json.loads(scan.read_text());scan.write_text(json.dumps({**original,'ranges':[{'start_ms':6500,'end_ms':9200}]}))
                    with patch('engine.youtube_metadata',return_value=({'duration':24,'formats':[f]},[f])):
                        r,folder=extract(Job(), 'https://www.youtube.com/watch?v=example',scan,root/'out','youtube',2,cut_mode='accurate')
                    self.assertEqual(r['status'],'completed',r);self.assertLessEqual(abs(r['clips'][0]['duration_delta_ms']),120)
                    a=frame(src,6.5);b=frame(folder/'clip_0001.mp4',0);self.assertEqual(len(a),len(b));self.assertLess(sum(abs(x-y) for x,y in zip(a,b))/len(a),12,(kind,r));print('ACCURATE_SEGMENTED',kind,r['clips'][0]['duration_delta_ms'])
                    scan.write_text(json.dumps(original))
            finally:srv.shutdown();srv.server_close();thread.join()
if __name__=='__main__':unittest.main()
