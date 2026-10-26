import 'package:flutter/material.dart';
import 'package:dio/dio.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../../core/constants/app_constants.dart';
import '../../core/network/api_service.dart';
import '../../core/theme/app_theme.dart';
import 'glass_widgets.dart';

Future<void> showServerConfigDialog(BuildContext context) async {
  await showDialog<void>(
    context: context,
    builder: (ctx) => const ServerConfigDialog(),
  );
}

class ServerConfigDialog extends StatefulWidget {
  const ServerConfigDialog({super.key});

  @override
  State<ServerConfigDialog> createState() => _ServerConfigDialogState();
}

class _ServerConfigDialogState extends State<ServerConfigDialog> {
  late final TextEditingController _urlCtrl;
  bool _testing = false;
  String? _testStatus;
  bool _testSuccess = false;

  static const String defaultLanUrl = 'http://192.168.220.44:8000';
  static const String defaultUsbUrl = 'http://127.0.0.1:8000';
  static const String defaultEmuUrl = 'http://10.0.2.2:8000';

  @override
  void initState() {
    super.initState();
    _urlCtrl = TextEditingController(text: ApiConstants.baseUrl);
  }

  @override
  void dispose() {
    _urlCtrl.dispose();
    super.dispose();
  }

  Future<void> _testConnection() async {
    final raw = _urlCtrl.text.trim().replaceAll(RegExp(r'/$'), '');
    if (raw.isEmpty) return;

    setState(() {
      _testing = true;
      _testStatus = null;
    });

    try {
      final dio = Dio(BaseOptions(
        connectTimeout: const Duration(seconds: 10),
        receiveTimeout: const Duration(seconds: 10),
      ));
      final resp = await dio.get('$raw/health');
      if (resp.statusCode == 200) {
        setState(() {
          _testSuccess = true;
          _testStatus = 'Connected to ROSE Backend successfully!';
        });
      } else {
        setState(() {
          _testSuccess = false;
          _testStatus = 'Server returned HTTP ${resp.statusCode}';
        });
      }
    } catch (e) {
      setState(() {
        _testSuccess = false;
        _testStatus = 'Cannot connect: $e';
      });
    } finally {
      setState(() => _testing = false);
    }
  }

  Future<void> _saveAndApply() async {
    final raw = _urlCtrl.text.trim().replaceAll(RegExp(r'/$'), '');
    if (raw.isEmpty) return;

    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('api_base_url', raw);
    ApiService.updateBaseUrl(raw);

    if (mounted) {
      Navigator.of(context).pop();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Server URL set to $raw'),
          backgroundColor: AppColors.roseBlue,
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return AlertDialog(
      backgroundColor: const Color(0xFF1E2235),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      title: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(
              color: AppColors.roseBlue.withValues(alpha: 0.15),
              borderRadius: BorderRadius.circular(10),
            ),
            child: const Icon(Icons.dns_rounded, color: AppColors.roseBlue, size: 24),
          ),
          const SizedBox(width: 12),
          const Expanded(
            child: Text(
              'Server Connection',
              style: TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.bold),
            ),
          ),
        ],
      ),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Specify the ROSE backend URL. If on Wi-Fi, use your PC LAN IP. If connected via USB, use 127.0.0.1 with adb reverse.',
              style: theme.textTheme.bodySmall?.copyWith(color: Colors.white70),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: _urlCtrl,
              style: const TextStyle(color: Colors.white, fontSize: 14),
              decoration: InputDecoration(
                labelText: 'Backend URL',
                labelStyle: const TextStyle(color: Colors.white70),
                hintText: 'http://172.16.43.247:8000',
                hintStyle: const TextStyle(color: Colors.white30),
                prefixIcon: const Icon(Icons.link_rounded, color: AppColors.roseBlue),
                filled: true,
                fillColor: Colors.black26,
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.2)),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.2)),
                ),
              ),
            ),
            const SizedBox(height: 12),
            const Text(
              'Quick Presets:',
              style: TextStyle(color: Colors.white60, fontSize: 12, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                _buildPresetChip('Wi-Fi (172.16.43.247)', defaultLanUrl),
                _buildPresetChip('USB Cable (127.0.0.1)', defaultUsbUrl),
                _buildPresetChip('Emulator (10.0.2.2)', defaultEmuUrl),
              ],
            ),
            const SizedBox(height: 16),
            if (_testStatus != null) ...[
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: _testSuccess
                      ? Colors.green.withValues(alpha: 0.15)
                      : Colors.red.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(
                    color: _testSuccess ? Colors.greenAccent : Colors.redAccent,
                    width: 0.8,
                  ),
                ),
                child: Row(
                  children: [
                    Icon(
                      _testSuccess ? Icons.check_circle_rounded : Icons.error_outline_rounded,
                      color: _testSuccess ? Colors.greenAccent : Colors.redAccent,
                      size: 18,
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _testStatus!,
                        style: TextStyle(
                          color: _testSuccess ? Colors.greenAccent : Colors.redAccent,
                          fontSize: 12,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
            ],
            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                icon: _testing
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white70),
                      )
                    : const Icon(Icons.wifi_tethering_rounded, size: 18),
                label: Text(_testing ? 'Testing Connection...' : 'Test Connection'),
                style: OutlinedButton.styleFrom(
                  foregroundColor: Colors.white,
                  side: BorderSide(color: Colors.white.withValues(alpha: 0.3)),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
                onPressed: _testing ? null : _testConnection,
              ),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancel', style: TextStyle(color: Colors.white60)),
        ),
        ElevatedButton(
          style: ElevatedButton.styleFrom(
            backgroundColor: AppColors.roseBlue,
            foregroundColor: Colors.white,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
          ),
          onPressed: _saveAndApply,
          child: const Text('Save & Apply'),
        ),
      ],
    );
  }

  Widget _buildPresetChip(String label, String url) {
    final isSelected = _urlCtrl.text.trim().replaceAll(RegExp(r'/$'), '') == url;
    return InkWell(
      onTap: () {
        setState(() {
          _urlCtrl.text = url;
          _testStatus = null;
        });
      },
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: isSelected ? AppColors.roseBlue : Colors.white.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(8),
          border: Border.all(
            color: isSelected ? AppColors.roseBlue : Colors.white.withValues(alpha: 0.15),
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            color: isSelected ? Colors.white : Colors.white70,
            fontSize: 11,
            fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
          ),
        ),
      ),
    );
  }
}
