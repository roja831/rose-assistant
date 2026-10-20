import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:go_router/go_router.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../auth/providers/auth_provider.dart';
import '../../../shared/providers/wake_word_provider.dart';

// ─── Model ────────────────────────────────────────────────────────────────────

class NewsArticle {
  final String id, title, category, summary, url, source;
  final String? imageUrl;
  final DateTime publishedAt;

  const NewsArticle({
    required this.id, required this.title, required this.category,
    required this.summary, required this.url, required this.source,
    this.imageUrl, required this.publishedAt,
  });

  factory NewsArticle.fromJson(Map<String, dynamic> j) => NewsArticle(
    id: j['id'] ?? '',
    title: j['title'] ?? '',
    category: j['category'] ?? '',
    summary: j['summary'] ?? '',
    url: j['url'] ?? '',
    source: j['source'] ?? 'Google News',
    imageUrl: j['image_url'],
    publishedAt: DateTime.parse(j['published_at'] ?? DateTime.now().toIso8601String()),
  );
}


class NewsRequest {
  final String category;
  final String lang;
  const NewsRequest(this.category, this.lang);
  
  @override
  bool operator ==(Object other) => identical(this, other) || (other is NewsRequest && other.category == category && other.lang == lang);
  
  @override
  int get hashCode => category.hashCode ^ lang.hashCode;
}

final newsProvider = FutureProvider.family<List<NewsArticle>, NewsRequest>((ref, request) async {
  try {
    final res = await ApiService.instance.get('${ApiConstants.news}?category=${request.category}&lang=${request.lang}');
    return (res.data as List).map((e) => NewsArticle.fromJson(e)).toList();
  } catch (_) {
    return <NewsArticle>[];
  }
});

// ─── Screen ───────────────────────────────────────────────────────────────────

class NewsScreen extends ConsumerStatefulWidget {
  const NewsScreen({super.key});

  @override
  ConsumerState<NewsScreen> createState() => _NewsScreenState();
}

class _NewsScreenState extends ConsumerState<NewsScreen> {
  String _selectedCategory = 'daily';
  String _selectedLang = 'en';
  final _categories = [
    {'id': 'daily', 'label': 'Daily Brief'},
    {'id': 'live', 'label': 'Live Headlines'},
    {'id': 'kerala', 'label': 'Kerala'},
    {'id': 'recommended', 'label': 'For You'},
    {'id': 'technology', 'label': 'Technology'},
    {'id': 'business', 'label': 'Business'},
    {'id': 'world', 'label': 'World'},
    {'id': 'sports', 'label': 'Sports'},
    {'id': 'science', 'label': 'Science'},
    {'id': 'health', 'label': 'Health'},
    {'id': 'entertainment', 'label': 'Entertainment'},
  ];

  final FlutterTts _tts = FlutterTts();
  bool _isBriefingPlaying = false;
  bool _isBriefingLoading = false;
  // Per-article TTS tracker
  String? _speakingArticleId;

  @override
  void initState() {
    super.initState();
    _initTts();
  }

  @override
  void dispose() {
    _tts.stop();
    super.dispose();
  }

  Future<void> _initTts() async {
    _tts.setStartHandler(() {
      if (mounted) setState(() => _isBriefingPlaying = true);
    });
    _tts.setCompletionHandler(() {
      if (mounted) {
        setState(() {
          _isBriefingPlaying = false;
          _speakingArticleId = null;
        });
      }
      ref.read(wakeWordAllowedProvider.notifier).state = true;
    });
    _tts.setCancelHandler(() {
      if (mounted) {
        setState(() {
          _isBriefingPlaying = false;
          _speakingArticleId = null;
        });
      }
      ref.read(wakeWordAllowedProvider.notifier).state = true;
    });
    _tts.setErrorHandler((_) {
      if (mounted) {
        setState(() {
          _isBriefingPlaying = false;
          _speakingArticleId = null;
        });
      }
      ref.read(wakeWordAllowedProvider.notifier).state = true;
    });
  }

  String _cleanTextForTts(String text) {
    var clean = text.replaceAll(RegExp(r'[*_#`]'), '');
    clean = clean.replaceAll(RegExp(
      r'[\u{1F600}-\u{1F64F}\u{1F300}-\u{1F5FF}\u{1F680}-\u{1F6FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{1F900}-\u{1F9FF}\u{1FA70}-\u{1FAFF}]',
      unicode: true), '');
    return clean;
  }

  Future<void> _applyVoiceSettings() async {
    final user = ref.read(currentUserProvider);
    final voiceId = user?.voiceId ?? 'kokoro_en_us_1';
    
    double rate = (user?.voiceSpeed ?? 1.0) * 0.5;
    await _tts.setSpeechRate(rate);
    await _tts.setVolume(1.0);

    double pitch = 1.0;
    if (voiceId == 'kokoro_en_us_2') {
      pitch = 1.3;
    }
    await _tts.setPitch(pitch);

    if (_selectedLang == 'ml') {
      await _tts.setLanguage('ml-IN');
    } else if (voiceId.contains('en_gb') || voiceId.contains('en_uk')) {
      await _tts.setLanguage('en-GB');
    } else if (voiceId.contains('en_au')) {
      await _tts.setLanguage('en-AU');
    } else {
      await _tts.setLanguage('en-US');
    }
  }

  Future<void> _toggleBriefing() async {
    if (_isBriefingPlaying) {
      await _tts.stop();
      if (mounted) setState(() => _isBriefingPlaying = false);
      ref.read(wakeWordAllowedProvider.notifier).state = true;
      return;
    }

    if (mounted) setState(() => _isBriefingLoading = true);
    ref.read(wakeWordAllowedProvider.notifier).state = false;

    try {
      final res = await ApiService.instance.get('${ApiConstants.news}/briefing');
      final script = res.data['voice_script'] as String;
      await _applyVoiceSettings();

      if (mounted) {
        setState(() {
          _isBriefingLoading = false;
          _isBriefingPlaying = true;
          _speakingArticleId = null;
        });
      }
      await _tts.speak(_cleanTextForTts(script));
    } catch (_) {
      if (mounted) {
        setState(() {
          _isBriefingLoading = false;
          _isBriefingPlaying = false;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Failed to load daily briefing.')),
        );
      }
      ref.read(wakeWordAllowedProvider.notifier).state = true;
    }
  }

  /// Speak a single article (title + summary). Toggle off if already speaking same article.
  Future<void> _toggleArticleTts(NewsArticle article) async {
    if (_speakingArticleId == article.id) {
      await _tts.stop();
      if (mounted) setState(() => _speakingArticleId = null);
      ref.read(wakeWordAllowedProvider.notifier).state = true;
      return;
    }
    await _tts.stop();
    ref.read(wakeWordAllowedProvider.notifier).state = false;
    await _applyVoiceSettings();
    if (mounted) {
      setState(() {
        _speakingArticleId = article.id;
        _isBriefingPlaying = false;
      });
    }
    final textToRead = '${article.title}. ${article.summary}';
    await _tts.speak(_cleanTextForTts(textToRead));
  }

  void _askRoseAbout(NewsArticle article) {
    final question = 'Tell me the complete details of this news: "${article.title}". Please search the web or read the full article at ${article.url} to give me a comprehensive overview.\n\nSummary context:\n${article.summary}';
    context.push('/chat', extra: {'initialMessage': question});
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final textColor = isDark ? AppColors.darkTextPrimary : AppColors.lightTextPrimary;
    final subtitleColor = isDark ? AppColors.darkTextSecondary : AppColors.lightTextSecondary;
    final newsAsync = ref.watch(newsProvider(NewsRequest(_selectedCategory, _selectedLang)));

    return ModuleScaffold(
      title: 'News Hub',
      icon: Icons.newspaper_rounded,
      accentColor: const Color(0xFFFF9F43),
      actions: [
        // Language Toggle
        Container(
          margin: const EdgeInsets.only(right: 8),
          decoration: BoxDecoration(
            color: isDark ? Colors.white10 : Colors.black.withValues(alpha: 0.05),
            borderRadius: BorderRadius.circular(20),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              GestureDetector(
                onTap: () => setState(() => _selectedLang = 'en'),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                  decoration: BoxDecoration(
                    color: _selectedLang == 'en' ? const Color(0xFFFF9F43) : Colors.transparent,
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: Text('EN', style: TextStyle(
                    fontSize: 12, fontWeight: FontWeight.bold,
                    color: _selectedLang == 'en' ? Colors.white : subtitleColor,
                  )),
                ),
              ),
              GestureDetector(
                onTap: () => setState(() => _selectedLang = 'ml'),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                  decoration: BoxDecoration(
                    color: _selectedLang == 'ml' ? const Color(0xFFFF9F43) : Colors.transparent,
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: Text('ML', style: TextStyle(
                    fontSize: 12, fontWeight: FontWeight.bold,
                    color: _selectedLang == 'ml' ? Colors.white : subtitleColor,
                  )),
                ),
              ),
            ],
          ),
        ),
        IconButton(
          onPressed: () => ref.invalidate(newsProvider(NewsRequest(_selectedCategory, _selectedLang))),
          icon: const Icon(Icons.refresh_rounded)),
      ],
      children: [
        // ── Daily Briefing Banner ─────────────────────────────────────────
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(20),
            gradient: LinearGradient(
              colors: [
                const Color(0xFFFF9F43).withValues(alpha: isDark ? 0.2 : 0.12),
                const Color(0xFFFF5252).withValues(alpha: isDark ? 0.1 : 0.06),
              ],
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
            ),
            border: Border.all(
              color: const Color(0xFFFF9F43).withValues(alpha: isDark ? 0.25 : 0.3)),
          ),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFF9F43).withValues(alpha: 0.2),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: const Text('Daily Briefing',
                        style: TextStyle(
                          color: Color(0xFFFF9F43),
                          fontWeight: FontWeight.bold, fontSize: 11)),
                    ),
                    const SizedBox(height: 8),
                    Text('Digital Newspaper & Daily Feed',
                      style: TextStyle(
                        fontWeight: FontWeight.bold, fontSize: 14,
                        color: textColor)),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              GestureDetector(
                onTap: _toggleBriefing,
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 200),
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(22),
                    gradient: AppColors.primaryGradient),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      _isBriefingLoading
                          ? const SizedBox(width: 16, height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2,
                                valueColor: AlwaysStoppedAnimation<Color>(Colors.white)))
                          : Icon(
                              _isBriefingPlaying ? Icons.stop_rounded : Icons.mic_rounded,
                              color: Colors.white, size: 16),
                      const SizedBox(width: 6),
                      Text(_isBriefingPlaying ? 'Stop' : '🎙️ Briefing',
                        style: const TextStyle(
                          color: Colors.white, fontSize: 12, fontWeight: FontWeight.bold)),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 20),

        // ── Category filter chips ─────────────────────────────────────────
        SizedBox(
          height: 44,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: _categories.length,
            separatorBuilder: (_, __) => const SizedBox(width: 8),
            itemBuilder: (_, i) {
              final cat = _categories[i];
              final isActive = _selectedCategory == cat['id'];
              return GestureDetector(
                onTap: () => setState(() => _selectedCategory = cat['id']!),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 200),
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(22),
                    gradient: isActive ? AppColors.primaryGradient : null,
                    color: isActive ? null
                      : (isDark ? Colors.white10 : Colors.black.withValues(alpha: 0.07)),
                    border: Border.all(
                      color: isActive ? Colors.transparent
                        : (isDark ? Colors.white12 : Colors.black12))),
                  child: Text(cat['label']!, style: TextStyle(
                    fontSize: 13, fontWeight: FontWeight.w600,
                    color: isActive ? Colors.white : subtitleColor)),
                ),
              );
            },
          ),
        ),
        const SizedBox(height: 20),

        // ── Article list ──────────────────────────────────────────────────
        newsAsync.when(
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.symmetric(vertical: 40),
              child: CircularProgressIndicator())),
          error: (e, _) => Center(
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 40),
              child: Text('$e', style: TextStyle(color: subtitleColor)))),
          data: (articles) {
            if (articles.isEmpty) {
              return GlassCard(
                padding: const EdgeInsets.all(40),
                child: Center(
                  child: Column(children: [
                    const Icon(Icons.newspaper_rounded, size: 48, color: AppColors.roseAmber),
                    const SizedBox(height: 12),
                    Text('No articles yet',
                      style: TextStyle(color: textColor, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 4),
                    Text('Pull to refresh', style: TextStyle(color: subtitleColor)),
                  ])));
            }

            return Column(
              children: articles.asMap().entries.map((entry) {
                final i = entry.key;
                final article = entry.value;
                final isSpeaking = _speakingArticleId == article.id;

                return GlassCard(
                  margin: const EdgeInsets.only(bottom: 16),
                  padding: EdgeInsets.zero,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      // Cover image
                      if (article.imageUrl != null && article.imageUrl!.isNotEmpty)
                        ClipRRect(
                          borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
                          child: Image.network(
                            article.imageUrl!, height: 160, width: double.infinity,
                            fit: BoxFit.cover,
                            errorBuilder: (_, __, ___) => const SizedBox.shrink())),

                      Padding(
                        padding: const EdgeInsets.fromLTRB(16, 14, 16, 0),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            // Category + source row
                            Row(children: [
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                decoration: BoxDecoration(
                                  borderRadius: BorderRadius.circular(6),
                                  color: const Color(0xFFFF9F43).withValues(alpha: 0.15)),
                                child: Text(article.category, style: const TextStyle(
                                  fontSize: 10, color: Color(0xFFFF9F43), fontWeight: FontWeight.w600))),
                              const SizedBox(width: 8),
                              Text(article.source,
                                style: TextStyle(fontSize: 11, color: subtitleColor, fontWeight: FontWeight.w500)),
                            ]),
                            const SizedBox(height: 8),
                            // Title
                            Text(article.title,
                              style: TextStyle(
                                color: textColor, fontSize: 14, fontWeight: FontWeight.w700),
                              maxLines: 2, overflow: TextOverflow.ellipsis),
                            const SizedBox(height: 6),
                            // Summary
                            Text(article.summary,
                              style: TextStyle(color: subtitleColor, fontSize: 13, height: 1.4),
                              maxLines: 3, overflow: TextOverflow.ellipsis),
                          ],
                        ),
                      ),

                      // ── Action row ──────────────────────────────────────
                      Padding(
                        padding: const EdgeInsets.fromLTRB(8, 8, 8, 8),
                        child: Row(children: [
                          // Speaker button
                          _ArticleAction(
                            icon: isSpeaking ? Icons.stop_rounded : Icons.volume_up_rounded,
                            label: isSpeaking ? 'Stop' : 'Listen',
                            color: isSpeaking ? AppColors.error : AppColors.roseBlue,
                            onTap: () => _toggleArticleTts(article),
                          ),
                          const SizedBox(width: 6),
                          // Read More
                          _ArticleAction(
                            icon: Icons.open_in_new_rounded,
                            label: 'Read More',
                            color: const Color(0xFFFF9F43),
                            onTap: () => launchUrl(
                              Uri.parse(article.url),
                              mode: LaunchMode.externalApplication),
                          ),
                          const SizedBox(width: 6),
                          // Ask Rose
                          _ArticleAction(
                            icon: Icons.auto_awesome_rounded,
                            label: 'Ask Rose',
                            color: AppColors.rosePurple,
                            gradient: AppColors.primaryGradient,
                            onTap: () => _askRoseAbout(article),
                          ),
                        ]),
                      ),
                    ],
                  ),
                ).animate(delay: (i * 60).ms).fadeIn().slideY(begin: 0.08);
              }).toList(),
            );
          },
        ),
      ],
    );
  }
}

// ── Article action button ─────────────────────────────────────────────────────
class _ArticleAction extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final LinearGradient? gradient;
  final VoidCallback onTap;

  const _ArticleAction({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
    this.gradient,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 150),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(18),
          gradient: gradient,
          color: gradient == null ? color.withValues(alpha: 0.12) : null,
          border: gradient == null
            ? Border.all(color: color.withValues(alpha: 0.3))
            : null),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 14,
              color: gradient != null ? Colors.white : color),
            const SizedBox(width: 5),
            Text(label,
              style: TextStyle(
                fontSize: 11, fontWeight: FontWeight.w700,
                color: gradient != null ? Colors.white : color)),
          ],
        ),
      ),
    );
  }
}
