import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/core/support/atlas_support.dart';

void main() {
  const id = 'a6455f44-5587-4a3c-a0a2-02920bcabf16';
  const notice = 'Souhaitez-vous une aide pour la lecture ?';
  const now = 1800000000000;
  Map<String, dynamic> body({
    Object key = id,
    Object text = notice,
    Object expires = now + 60000,
  }) =>
      <String, dynamic>{
        'server_now': now,
        'support_message': <String, dynamic>{
          'id': key,
          'text': text,
          'expires_at': expires,
        },
      };

  Future<AtlasSupport> launch(WidgetTester tester) async {
    final key = GlobalKey<NavigatorState>();
    final inbox = AtlasSupport()..bind(key);
    addTearDown(inbox.dispose);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpWidget(MaterialApp(
      navigatorKey: key,
      home: const Scaffold(body: Text('Direct')),
    ));
    return inbox;
  }

  testWidgets('accusé après rendu, sans interrompre le direct', (tester) async {
    final inbox = await launch(tester);
    final data = body();
    expect(inbox.requestFields, {'support_capable': true});
    inbox.receive(data);
    expect(inbox.requestFields.containsKey('support_ack'), isFalse);
    await tester.pump();
    expect(find.text('Direct'), findsOneWidget);
    expect(find.text(notice), findsOneWidget);
    expect(inbox.requestFields['support_ack'], id);
    inbox.receive(data);
    await tester.pump(const Duration(seconds: 21));
    expect(find.text(notice), findsNothing);
    inbox.receive(data);
    await tester.pump();
    expect(find.text(notice), findsNothing);
    expect(inbox.requestFields['support_ack'], id);
    inbox.receive(<String, dynamic>{}, sentAck: id);
    expect(inbox.requestFields, {'support_capable': true});
    inbox.dispose();
    expect(inbox.requestFields, isEmpty);
  });

  testWidgets('refuse les avis périmés et mal formés', (tester) async {
    final inbox = await launch(tester);
    for (final data in [
      body(expires: now),
      body(expires: 'demain'),
      body(key: 'abc'),
      body(text: ' '),
      body(text: 'ligne\nligne'),
      body(text: 'a' * 241),
      body(text: 1),
    ]) {
      inbox.receive(data);
      await tester.pump();
      expect(find.byIcon(Icons.support_agent_rounded), findsNothing);
      expect(inbox.requestFields.containsKey('support_ack'), isFalse);
    }
  });

  testWidgets('veille et retour avant expiration', (tester) async {
    final inbox = await launch(tester);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    inbox.receive(body());
    await tester.pump();
    expect(find.text(notice), findsNothing);
    expect(inbox.requestFields.containsKey('support_ack'), isFalse);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    inbox.receive(body(expires: now + 500));
    await tester.pump();
    expect(find.text(notice), findsOneWidget);
    await tester.pump(const Duration(seconds: 1));
    expect(find.text(notice), findsNothing);
  });
}
