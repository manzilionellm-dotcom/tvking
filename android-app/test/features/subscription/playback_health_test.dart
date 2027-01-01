// =========================================================
//  playback_health_test.dart — Qualité de lecture en %
// =========================================================
//  Règle : part du temps où l'image a joué. Une attente de moins de
//  3 s (zap) ne compte pas. Moins de 10 s observées : pas de chiffre.
// =========================================================
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/subscription/data/playback_health.dart';

void main() {
  late int now;
  late PlaybackHealth health;

  setUp(() {
    now = 1000000;
    health = PlaybackHealth(clock: () => now);
  });

  test('rien à l\'écran : pas de pourcentage', () {
    now += 60000;
    expect(health.takePercent(), isNull);
  });

  test('lecture sans attente : 100 %', () {
    health.mark(stalled: false);
    now += 60000;
    expect(health.takePercent(), 100);
  });

  test('un cinquième du temps à charger : 80 %', () {
    health.mark(stalled: false);
    now += 48000;
    health.mark(stalled: true);
    now += 12000;
    health.mark(stalled: false);
    expect(health.takePercent(), 80);
  });

  test('l\'ouverture d\'une chaîne (moins de 3 s) ne compte pas', () {
    health.mark(stalled: true);
    now += 2000;
    health.mark(stalled: false);
    now += 28000;
    expect(health.takePercent(), 100);
  });

  test('trop court pour juger : pas de chiffre, jamais 0 % inventé', () {
    health.mark(stalled: true);
    now += 5000;
    expect(health.takePercent(), isNull);
  });

  test('bloqué tout le temps : 0 %', () {
    health.mark(stalled: true);
    now += 30000;
    expect(health.takePercent(), 0);
  });

  test('un signal précoce conserve la fenêtre encore trop courte', () {
    health.mark(stalled: false);
    now += 6000;
    expect(health.takePercent(), isNull);
    health.mark(stalled: true);
    now += 4000;
    expect(health.takePercent(), 60);
  });

  test('un blocage continu ne se transforme pas en petits zaps', () {
    health.mark(stalled: true);
    for (int i = 0; i < 4; i++) {
      now += 2000;
      expect(health.takePercent(), isNull);
    }
    now += 2000;
    expect(health.takePercent(), 0);
  });

  test('une confirmation tardive préserve le temps observé pendant le POST', () {
    health.mark(stalled: false);
    now += 10000;
    final first = health.snapshot()!;
    expect(first.percent, 100);
    health.mark(stalled: true);
    now += 10000;
    health.mark(stalled: false);
    health.confirm(first);
    health.confirm(first);
    expect(health.takePercent(), 0);
    expect(health.snapshot(), isNull);
  });

  test('un changement de chaîne isole mesures et confirmations', () {
    health.mark(stalled: true);
    now += 10000;
    final old = health.snapshot()!;
    health.resetWindow();
    health.mark(stalled: false);
    now += 10000;
    health.confirm(old);
    expect(health.takePercent(), 100);
  });

  test('chaque signal repart de zéro ; lecteur fermé = on ne compte plus', () {
    health.mark(stalled: false);
    now += 20000;
    expect(health.takePercent(), 100);
    health.mark(stalled: true);
    now += 20000;
    expect(health.takePercent(), 0);
    health.stop();
    now += 60000;
    expect(health.takePercent(), isNull);
  });
}
