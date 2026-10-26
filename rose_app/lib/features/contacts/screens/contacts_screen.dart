import 'dart:async';
import 'package:flutter/material.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart';

/// A saved contact alias learned by the proactive agent (e.g. "brother" -> +91...).
class SavedContact {
  final String id, name;
  final String? phone;
  final String? relationshipType;
  final String? organization;
  final DateTime? createdAt;

  const SavedContact({
    required this.id,
    required this.name,
    this.phone,
    this.relationshipType,
    this.organization,
    this.createdAt,
  });

  factory SavedContact.fromJson(Map<String, dynamic> j) => SavedContact(
    id: j['id'] ?? '',
    name: j['name'] ?? '',
    phone: j['phone'],
    relationshipType: j['relationship_type'],
    organization: j['organization'],
    createdAt: j['created_at'] != null ? DateTime.tryParse(j['created_at']) : null,
  );
}

class ContactsScreen extends StatefulWidget {
  const ContactsScreen({super.key});
  @override
  State<ContactsScreen> createState() => _ContactsScreenState();
}

class _ContactsScreenState extends State<ContactsScreen> {
  List<SavedContact> _contacts = [];
  bool _loading = true;
  String? _error;
  StreamSubscription? _domainChanges;

  @override
  void initState() {
    super.initState();
    _load();
    _domainChanges = ChatIntentBroadcaster.instance.stream.listen((module) {
      if (module == 'contacts' || module == 'contact' || module == 'MANAGE_CONTACT') {
        _load();
      }
    });
  }

  @override
  void dispose() {
    _domainChanges?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    if (!mounted) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await ApiService.instance.get(ApiConstants.contacts);
      setState(() {
        _contacts = (res.data as List)
            .map((e) => SavedContact.fromJson(e as Map<String, dynamic>))
            .toList();
        _loading = false;
      });
    } catch (e) {
      setState(() {
        _error = 'Could not load contacts';
        _loading = false;
      });
    }
  }

  Future<void> _delete(SavedContact c) async {
    try {
      await ApiService.instance.delete('${ApiConstants.contacts}/${c.id}');
      setState(() => _contacts.removeWhere((x) => x.id == c.id));
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Failed to delete contact')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return ModuleScaffold(
      title: 'Saved Contacts',
      icon: Icons.book_rounded,
      accentColor: const Color(0xFF0984E3),
      actions: [
        IconButton(
          icon: const Icon(Icons.refresh_rounded, color: Colors.white70),
          tooltip: 'Refresh contacts',
          onPressed: _load,
        ),
      ],
      children: [
        GlassCard(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                "These are the contact aliases ROSE has learned "
                "(\"brother\", \"mom\", ...) so it can auto-send WhatsApp / calls.",
                style: Theme.of(context).textTheme.bodySmall,
              ),
              const SizedBox(height: 8),
              if (_error != null)
                Text(_error!, style: const TextStyle(color: Colors.deepOrangeAccent))
              else if (_loading)
                const Center(child: Padding(
                  padding: EdgeInsets.all(24),
                  child: CircularProgressIndicator(),
                ))
              else if (_contacts.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(20),
                  child: Center(child: Text('No contacts saved yet. Tell ROSE '
                      '"save brother\'s number as 9876543210" and it will appear here.')),
                )
              else
                ..._contacts.map(_buildRow),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildRow(SavedContact c) {
    final theme = Theme.of(context);
    final phone = _maskPhone(c.phone);
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: CircleAvatar(
        backgroundColor: AppColors.roseBlue.withValues(alpha: 0.15),
        child: Text(c.name.isNotEmpty ? c.name[0].toUpperCase() : '?',
            style: const TextStyle(color: AppColors.roseBlue)),
      ),
      title: Text(c.name, style: const TextStyle(fontWeight: FontWeight.w600)),
      subtitle: Text(
        [phone, c.relationshipType, c.organization]
            .where((x) => x != null && x.isNotEmpty)
            .join(' • '),
        style: theme.textTheme.bodySmall,
      ),
      trailing: IconButton(
        icon: const Icon(Icons.delete_outline_rounded, color: Colors.deepOrangeAccent),
        onPressed: () async {
          final ok = await showDialog<bool>(
            context: context,
            builder: (ctx) => AlertDialog(
              title: const Text('Delete contact?'),
              content: Text('ROSE will no longer know who "${c.name}" is for auto-send. '
                  'You can re-teach it anytime.'),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(ctx, false),
                  child: const Text('Cancel'),
                ),
                TextButton(
                  onPressed: () => Navigator.pop(ctx, true),
                  child: const Text('Delete'),
                ),
              ],
            ),
          );
          if (ok == true) _delete(c);
        },
      ),
    );
  }

  String? _maskPhone(String? p) {
    if (p == null || p.isEmpty) return null;
    if (p.length <= 6) return p;
    return '${p.substring(0, 3)}****${p.substring(p.length - 2)}';
  }
}