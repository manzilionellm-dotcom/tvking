"""Install only in the review recipe after native preparation and ID guard."""
import hashlib
from pathlib import Path
import shutil
here = Path(__file__).resolve().parent
app = Path('android/app')
assert 'applicationId = "com.manzilionellm.tvking.emotionreview3"' in (app/'build.gradle.kts').read_text()
src = app/'src/main'
movie = here/'Emotion-TV-3D-Cinema-60fps.mp4'
assert hashlib.sha256(movie.read_bytes()).hexdigest() == '9803bff0b8bd863060ad9f1723cca7382ac2315d8dc2da82608e84dd7edf682a'
(src/'assets').mkdir(exist_ok=True)
shutil.copyfile(movie, src/'assets'/movie.name)
compact = here / 'emotion-cinema-720.mp4'
assert hashlib.sha256(compact.read_bytes()).hexdigest() == '8708069ef6fa2045c7f0ed1b6f8dad0347e98b98e4d29aa3a0e52b8d011707a1'
shutil.copyfile(compact, src/'assets'/compact.name)
dest = src/'kotlin/review/emotion'
dest.mkdir(exist_ok=True, parents=True)
shutil.copyfile(here/'EmotionCinema.kt', dest/'EmotionCinema.kt')
main, = (src/'kotlin').rglob('MainActivity.kt')
s = main.read_text()
needle = 'class MainActivity : FlutterFragmentActivity() {'
dispatch = 'override fun dispatchKeyEvent(event: android.view.KeyEvent): Boolean {'
assert s.count(needle) == s.count(dispatch) == 1
s = s.replace(needle, needle + """
    private val cinema = review.emotion.EmotionCinema(this)

    // Keep Flutter inside the Android view hierarchy across screen-off/on.
    // The movie and the live player each own and release their own surface.
    override fun getRenderMode() = io.flutter.embedding.android.RenderMode.texture

    override fun onCreate(savedInstanceState: android.os.Bundle?) {
        super.onCreate(savedInstanceState)
        cinema.attach(savedInstanceState != null)
    }

    override fun onPause() {
        cinema.close()
        super.onPause()
    }
""")
main.write_text(s.replace(dispatch, dispatch + '\n        if (cinema.skip(event)) return true'))
opening = Path('lib/features/emotion/presentation/emotion_opening.dart')
s = opening.read_text()
needle = 'final ready = widget.ready ?? emotionStartupLoad;'
assert s.count(needle) == 1
opening.write_text(s.replace(needle, """// Android renders the approved clip once, while Flutter can already
    // focus the current row. The playlist connection overlay stays separate.
    final ready = const bool.fromEnvironment('EMOTION_NATIVE_CINEMA')
        ? null : (widget.ready ?? emotionStartupLoad);"""))
