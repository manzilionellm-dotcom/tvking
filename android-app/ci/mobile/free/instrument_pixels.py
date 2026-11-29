from pathlib import Path
import sys
import shutil
root=Path(sys.argv[1]).resolve()
assets=Path(__file__).resolve().parent
android=root/'packages/novatube_video/android/src/main'
target=android/'kotlin/com/manzilionellm/novatube_video/NativeVideoView.kt'
java=android/'java/com/manzilionellm/novatube_video/NumericFrameMarker.java'
java.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(assets/java.name,java)
text=target.read_text()
def once(old,new):
    global text
    assert text.count(old)==1,old
    text=text.replace(old,new)
once('    private fun qaPlane(e: Int,', (assets/'native-fixture.kt').read_text()+'\n    private fun qaPlane(e: Int,')
once('                qaPlane(1)\n', '                qaPlane(1)\n                qaSchedulePixelCopies()\n')
once('        qaPlane(6)\n','        qaPlane(6)\n        qaSurface(0,31)\n')
once('            qaPlane(7)\n','            qaPlane(7)\n            qaSurface(0,32)\n')
once('        qaPlane(4, if (fresh(eventTime))', '        qaFirstOutput=output\n        qaSurface(0,33)\n        qaPlane(4, if (fresh(eventTime))')
target.write_text(text)
