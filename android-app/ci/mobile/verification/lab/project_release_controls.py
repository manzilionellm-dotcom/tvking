"""Pixel observations keep their original sizes. Derive UI touches in Android's logical input space."""
from pathlib import Path
r=Path(__file__).parent
def patch(name,old,new):
    p=r/name;s=p.read_text()
    if s.count(old)!=1:raise ValueError((name,old,s.count(old)))
    p.write_text(s.replace(old,new))

def imp(name,line):
    patch(name,line,"from input_space import geometry, project, logical_image\n"+line)
if (r/'one_stream.py').is_file():
    imp('one_stream.py','from poster_probe import screen')
    patch('one_stream.py','    w,h=screen().size','''    coords=geometry();w,h=coords["logical"]
    captured_size=list(screen().size)
    emit("zap-input-coordinate-space",logical_geometry=coords,screen_pixels=captured_size,
         point=[round(w*.44),round(h*.83),round(w*.44),round(h*.17)],injection_ms=265)''')
    imp('precast_zap.py','from poster_probe import screen')
    patch('precast_zap.py','            w,h=screen().size','''            coords=geometry();w,h=coords["logical"]
            emit("precast-input-coordinate-space",logical_geometry=coords,screen_pixels=list(screen().size),
                 point=[round(w*.44),round(h*.83),round(w*.44),round(h*.17)],injection_ms=265)''')
    imp('media.py','from native_capture import AndroidCapture, MissingCapture')
    patch('media.py','    try:return screenshot().size','    try:return tuple(geometry()["logical"])')
    imp('gallery_reopen_qa.py','from media_fixture import witness')
    patch('gallery_reopen_qa.py','                        name, (x,y) = correction','''                        name, pixel = correction
                        x,y=project(pixel,image.size)''')
    patch('gallery_reopen_qa.py','                    x,y=play','''                    x,y=project(play,image.size)''')
    patch('gallery_reopen_qa.py','button_touch={"point":[x,y],"ms":elapsed','button_touch={"point":[x,y],"capture_point":list(play),"capture_size":list(image.size),"ms":elapsed')
    imp('recover_external.py','from poster_probe import screen')
    patch('recover_external.py','        app, (x, y) = match','        app,pixel=match\n        x,y=project(pixel,image.size)')
    imp('phone_cast_return.py','from media_fixture import witness')
    patch('phone_cast_return.py','                confidence,x,y=button','                confidence,px,py=button\n                x,y=project((px,py),im.size)')
    patch('phone_cast_return.py','                w,h=im.size\n                adb','                w,h=geometry()["logical"]\n                adb')
    patch('phone_cast_return.py','            w,h=im.size;x,y=round(.49*w),round(.49*h)','            w,h=geometry()["logical"];x,y=round(.49*w),round(.49*h)')
if (r/'seven_film_ui.py').is_file() and 'def current():return display(str(ui_dir))' in (r/'cast-device.py').read_text():
    patch('cast-device.py','        def current():return display(str(ui_dir))','''        from input_space import logical_image,geometry
        emit("film-coordinate-space",logical=geometry(),source_screen=list(display(str(ui_dir)).size))
        def current():return logical_image(display(str(ui_dir)))''')
    patch('cast-device.py',"method='physical coordinates'","method='rendered control mapped to current Android input geometry'")
