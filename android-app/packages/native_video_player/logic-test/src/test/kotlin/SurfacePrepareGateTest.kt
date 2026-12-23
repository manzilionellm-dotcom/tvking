import com.manzilionellm.native_video_player.logic.GlSurfaceGate
import com.manzilionellm.native_video_player.logic.SurfacePrepareGate
import com.manzilionellm.native_video_player.logic.SurfacePrepareGate.Decision
import kotlin.test.Test
import kotlin.test.assertEquals

class SurfacePrepareGateTest {
    @Test
    fun aucunPrepareAvantUneSurfaceValideEtMesurable() {
        for ((valid, width, height) in listOf(
            Triple(false, 1280, 720), Triple(true, 0, 720), Triple(true, 1280, 0),
        )) {
            assertEquals(Decision.WAIT, decide(ready = GlSurfaceGate.effectsReady(valid, width, height)))
        }
        assertEquals(Decision.PREPARE, decide(ready = GlSurfaceGate.effectsReady(true, 1280, 720)))
    }

    @Test
    fun leDelaiSansSurfaceEchoueAuLieuDePreparerLeDecodeur() {
        assertEquals(Decision.FAIL, decide(ready = false, timedOut = true))
        // L'arrivée au dernier instant reste autorisée : aucune durée minimale.
        assertEquals(Decision.PREPARE, decide(ready = true, timedOut = true))
    }

    @Test
    fun uneAttenteAnnuleeIgnoreSurfaceEtMinuteurTardifs() {
        for (ready in listOf(false, true)) {
            for (timeout in listOf(false, true)) {
                assertEquals(Decision.IGNORE, decide(ready, pending = false, timedOut = timeout))
                assertEquals(Decision.IGNORE, decide(ready, current = false, timedOut = timeout))
            }
        }
    }

    @Test
    fun sansOptInLeCheminDirectPeutToujoursPreparerSansSurface() {
        assertEquals(Decision.PREPARE, decide(ready = false, required = false))
        assertEquals(Decision.PREPARE, decide(ready = false, required = false, timedOut = true))
    }

    private fun decide(
        ready: Boolean,
        required: Boolean = true,
        pending: Boolean = true,
        current: Boolean = true,
        timedOut: Boolean = false,
    ) = SurfacePrepareGate.decide(required, ready, pending, current, timedOut)
}
