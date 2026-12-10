import 'package:flutter/material.dart';

import 'app_controller.dart';
import 'ui/home_page.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const SixthSenseApp());
}

class SixthSenseApp extends StatefulWidget {
  const SixthSenseApp({super.key});
  @override
  State<SixthSenseApp> createState() => _SixthSenseAppState();
}

class _SixthSenseAppState extends State<SixthSenseApp> {
  final AppController c = AppController();

  @override
  void initState() {
    super.initState();
    c.init();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'SixthSense móvil',
      theme: ThemeData(colorSchemeSeed: Colors.teal, brightness: Brightness.dark, useMaterial3: true),
      home: HomePage(c: c),
    );
  }
}
