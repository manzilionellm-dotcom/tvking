"""Read only completed, sized 7 MOTION Gallery videos; Android may publish NULL-sized pending rows."""
import re
from labui import PACKAGE,adb
def rows(text):
    result=set()
    for line in text.splitlines():
        values=dict(re.findall(r"(?:^Row: \d+ |, )([a-z_]+)=([^,]*)",line))
        size=(values.get('_size') or '').strip()
        ident=(values.get('_id') or '').strip()
        if (values.get('owner_package_name')==PACKAGE and values.get('is_pending')=='0'
            and values.get('mime_type')=='video/mp4' and values.get('relative_path','').rstrip('/')=='Movies/7 MOTION'
            and values.get('_display_name','').startswith('7MOTION_') and size.isdecimal() and int(size)>0 and ident.isdecimal()):
            result.add(int(ident))
    return result
def visible():
    return rows(adb('shell','content','query','--uri','content://media/external/video/media','--projection',
                    '_id:mime_type:owner_package_name:is_pending:relative_path:_display_name:_size'))
