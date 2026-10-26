import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../core/constants/app_constants.dart';
import '../../../core/theme/app_theme.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../models/youtube_models.dart';
import '../providers/youtube_learning_provider.dart';

class YouTubeLearningScreen extends ConsumerStatefulWidget {
  const YouTubeLearningScreen({super.key});

  @override
  ConsumerState<YouTubeLearningScreen> createState() => _YouTubeLearningScreenState();
}

class _YouTubeLearningScreenState extends ConsumerState<YouTubeLearningScreen> {
  final TextEditingController _urlController = TextEditingController();
  bool _isSubmitting = false;
  Timer? _pollingTimer;

  @override
  void initState() {
    super.initState();
    // Poll active videos every 3 seconds if any video is processing
    _pollingTimer = Timer.periodic(const Duration(seconds: 3), (_) {
      final videosAsync = ref.read(youtubeVideosProvider);
      videosAsync.whenData((videos) {
        if (videos.any((v) => v.isProcessing)) {
          ref.invalidate(youtubeVideosProvider);
        }
      });
    });
  }

  @override
  void dispose() {
    _pollingTimer?.cancel();
    _urlController.dispose();
    super.dispose();
  }

  Future<void> _handleAnalyze() async {
    final url = _urlController.text.trim();
    if (url.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Please enter or paste a valid YouTube URL.')),
      );
      return;
    }

    setState(() => _isSubmitting = true);
    final res = await YouTubeLearningNotifier.analyzeVideo(url);
    setState(() => _isSubmitting = false);

    if (mounted) {
      if (res != null && res['status'] == 'success') {
        _urlController.clear();
        ref.invalidate(youtubeVideosProvider);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(res['message'] ?? 'Video queued for local processing!'),
            backgroundColor: AppColors.success,
          ),
        );
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Failed to queue video. Check URL or Ollama status.'),
            backgroundColor: AppColors.error,
          ),
        );
      }
    }
  }

  Future<void> _handleRetry(String videoId) async {
    final ok = await YouTubeLearningNotifier.retryVideo(videoId);
    if (mounted) {
      ref.invalidate(youtubeVideosProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(ok ? 'Retrying analysis...' : 'Failed to retry.'),
          backgroundColor: ok ? AppColors.success : AppColors.error,
        ),
      );
    }
  }

  Future<void> _handleDelete(String videoId) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF1E1F28),
        title: const Text('Delete Video Analysis?', style: TextStyle(color: Colors.white)),
        content: const Text(
          'This will remove the transcript, summaries, and local vector embeddings.',
          style: TextStyle(color: Colors.white70),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel', style: TextStyle(color: Colors.white54)),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: Colors.redAccent),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete', style: TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );

    if (confirmed == true) {
      await YouTubeLearningNotifier.deleteVideo(videoId);
      ref.invalidate(youtubeVideosProvider);
    }
  }

  void _openStudyHub(YouTubeVideoItem video) {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => YouTubeStudyHubScreen(videoId: video.id),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final aiStatusAsync = ref.watch(localAiStatusProvider);
    final videosAsync = ref.watch(youtubeVideosProvider);

    return ModuleScaffold(
      title: 'YouTube Learning',
      icon: Icons.smart_display_rounded,
      accentColor: const Color(0xFFFF3838),
      actions: [
        IconButton(
          icon: const Icon(Icons.refresh_rounded),
          tooltip: 'Refresh',
          onPressed: () {
            ref.invalidate(localAiStatusProvider);
            ref.invalidate(youtubeVideosProvider);
          },
        ),
      ],
      children: [
        // Local Hardware & Model Status Banner
        aiStatusAsync.when(
          data: (status) => _buildHardwareStatusCard(status),
          loading: () => const SizedBox.shrink(),
          error: (_, __) => const SizedBox.shrink(),
        ),
        const SizedBox(height: 16),

        // Analyze Video Input Box
        _buildInputCard(),
        const SizedBox(height: 24),

        // Header for analyzed videos
        const Row(
          children: [
            Icon(Icons.video_library_rounded, color: Color(0xFFFF4757), size: 20),
            SizedBox(width: 8),
            Text(
              'Your Analyzed Videos',
              style: TextStyle(
                color: Colors.white,
                fontSize: 18,
                fontWeight: FontWeight.bold,
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),

        // Video List
        videosAsync.when(
          data: (videos) {
            if (videos.isEmpty) {
              return _buildEmptyState();
            }
            return Column(
              children: videos.map((v) => _buildVideoCard(v)).toList(),
            );
          },
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.all(32),
              child: CircularProgressIndicator(color: Color(0xFFFF4757)),
            ),
          ),
          error: (err, _) => Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Text(
                'Failed to load videos: $err',
                style: const TextStyle(color: Colors.white54),
              ),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildHardwareStatusCard(LocalAIStatus status) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: status.available
            ? const Color(0xFF00CEC9).withValues(alpha: 0.08)
            : Colors.amber.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: status.available
              ? const Color(0xFF00CEC9).withValues(alpha: 0.3)
              : Colors.amber.withValues(alpha: 0.4),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                status.available ? Icons.memory_rounded : Icons.warning_amber_rounded,
                color: status.available ? const Color(0xFF00CEC9) : Colors.amber,
                size: 20,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  status.available ? '100% Local AI • Ollama (RTX 3050 Optimized)' : 'Local Ollama Offline',
                  style: TextStyle(
                    color: status.available ? const Color(0xFF00CEC9) : Colors.amber,
                    fontWeight: FontWeight.bold,
                    fontSize: 13,
                  ),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                decoration: BoxDecoration(
                  color: status.available ? AppColors.success.withValues(alpha: 0.2) : Colors.red.withValues(alpha: 0.2),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  status.available ? 'Zero Cloud' : 'Offline',
                  style: TextStyle(
                    color: status.available ? AppColors.success : Colors.redAccent,
                    fontSize: 10,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            status.available
                ? 'Text Model: ${status.preferredText ?? "qwen2.5:0.5b"} • Vision Model: ${status.hasVision ? (status.preferredVision ?? "gemma3:4b") : "Unavailable (Transcript only)"}'
                : 'Ollama is not running locally. Transcripts and video frames will NOT be sent to cloud providers.',
            style: const TextStyle(color: Colors.white70, fontSize: 11),
          ),
        ],
      ),
    );
  }

  Widget _buildInputCard() {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.04),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            'Analyze Any YouTube Video',
            style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          const Text(
            'Extracts transcript, analyzes key slides locally, and creates flashcards & MCQs.',
            style: TextStyle(color: Colors.white54, fontSize: 12),
          ),
          const SizedBox(height: 14),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _urlController,
                  style: const TextStyle(color: Colors.white, fontSize: 13),
                  decoration: InputDecoration(
                    hintText: 'Paste YouTube video link here...',
                    hintStyle: const TextStyle(color: Colors.white38, fontSize: 12),
                    prefixIcon: const Icon(Icons.link_rounded, color: Color(0xFFFF4757), size: 18),
                    filled: true,
                    fillColor: Colors.white.withValues(alpha: 0.05),
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none,
                    ),
                    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              IconButton(
                style: IconButton.styleFrom(
                  backgroundColor: Colors.white.withValues(alpha: 0.08),
                  padding: const EdgeInsets.all(12),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                ),
                icon: const Icon(Icons.content_paste_rounded, color: Colors.white70, size: 18),
                tooltip: 'Paste from clipboard',
                onPressed: () async {
                  final data = await Clipboard.getData('text/plain');
                  if (data?.text != null) {
                    _urlController.text = data!.text!.trim();
                  }
                },
              ),
            ],
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              style: ElevatedButton.styleFrom(
                backgroundColor: const Color(0xFFFF4757),
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 13),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              ),
              onPressed: _isSubmitting ? null : _handleAnalyze,
              icon: _isSubmitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  : const Icon(Icons.auto_awesome, size: 18),
              label: Text(
                _isSubmitting ? 'Queueing Video...' : 'Analyze with Local AI',
                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState() {
    return Container(
      padding: const EdgeInsets.all(32),
      alignment: Alignment.center,
      child: Column(
        children: [
          Icon(Icons.video_collection_outlined, size: 54, color: Colors.white.withValues(alpha: 0.2)),
          const SizedBox(height: 12),
          const Text(
            'No videos analyzed yet.',
            style: TextStyle(color: Colors.white70, fontSize: 15, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          const Text(
            'Paste a YouTube lecture or tutorial link above to generate study summaries and flashcards locally.',
            style: TextStyle(color: Colors.white38, fontSize: 12),
            textAlign: TextAlign.center,
          ),
        ],
      ),
    );
  }

  Widget _buildVideoCard(YouTubeVideoItem video) {
    final isProcessing = video.isProcessing;

    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.04),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white12),
      ),
      child: InkWell(
        onTap: () => _openStudyHub(video),
        borderRadius: BorderRadius.circular(16),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Video Thumbnail
                  ClipRRect(
                    borderRadius: BorderRadius.circular(10),
                    child: Stack(
                      children: [
                        Image.network(
                          video.thumbnailUrl,
                          width: 100,
                          height: 60,
                          fit: BoxFit.cover,
                          errorBuilder: (_, __, ___) => Container(
                            width: 100,
                            height: 60,
                            color: Colors.white12,
                            child: const Icon(Icons.video_library_rounded, color: Colors.white38),
                          ),
                        ),
                        if (video.durationSeconds > 0)
                          Positioned(
                            bottom: 4,
                            right: 4,
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                              decoration: BoxDecoration(
                                color: Colors.black.withValues(alpha: 0.8),
                                borderRadius: BorderRadius.circular(4),
                              ),
                              child: Text(
                                video.formattedDuration,
                                style: const TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.bold),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 12),

                  // Title & Channel
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          video.title,
                          style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.bold),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                        const SizedBox(height: 4),
                        Text(
                          video.channel,
                          style: const TextStyle(color: Colors.white54, fontSize: 12),
                        ),
                      ],
                    ),
                  ),

                  // Actions
                  PopupMenuButton<String>(
                    icon: const Icon(Icons.more_vert, color: Colors.white54, size: 20),
                    color: const Color(0xFF1E1F28),
                    onSelected: (val) {
                      if (val == 'open') _openStudyHub(video);
                      if (val == 'retry') _handleRetry(video.id);
                      if (val == 'delete') _handleDelete(video.id);
                    },
                    itemBuilder: (_) => [
                      const PopupMenuItem(
                        value: 'open',
                        child: Row(
                          children: [
                            Icon(Icons.menu_book_rounded, size: 16, color: Color(0xFF00CEC9)),
                            SizedBox(width: 8),
                            Text('Study Hub', style: TextStyle(color: Colors.white, fontSize: 13)),
                          ],
                        ),
                      ),
                      if (video.isFailed)
                        const PopupMenuItem(
                          value: 'retry',
                          child: Row(
                            children: [
                              Icon(Icons.refresh_rounded, size: 16, color: Colors.amber),
                              SizedBox(width: 8),
                              Text('Retry Analysis', style: TextStyle(color: Colors.white, fontSize: 13)),
                            ],
                          ),
                        ),
                      const PopupMenuItem(
                        value: 'delete',
                        child: Row(
                          children: [
                            Icon(Icons.delete_outline_rounded, size: 16, color: Colors.redAccent),
                            SizedBox(width: 8),
                            Text('Delete', style: TextStyle(color: Colors.white, fontSize: 13)),
                          ],
                        ),
                      ),
                    ],
                  ),
                ],
              ),

              // Processing Progress Bar
              if (isProcessing) ...[
                const SizedBox(height: 10),
                ClipRRect(
                  borderRadius: BorderRadius.circular(4),
                  child: LinearProgressIndicator(
                    value: video.progress > 0 ? video.progress : null,
                    backgroundColor: Colors.white10,
                    valueColor: const AlwaysStoppedAnimation(Color(0xFFFF4757)),
                    minHeight: 4,
                  ),
                ),
                const SizedBox(height: 6),
                Row(
                  children: [
                    const SizedBox(
                      width: 12,
                      height: 12,
                      child: CircularProgressIndicator(strokeWidth: 1.5, color: Color(0xFFFF4757)),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        video.progressMessage.isNotEmpty
                            ? video.progressMessage
                            : 'Processing with Local Ollama...',
                        style: const TextStyle(color: Colors.white70, fontSize: 11),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    Text(
                      '${(video.progress * 100).toInt()}%',
                      style: const TextStyle(color: Color(0xFFFF4757), fontSize: 11, fontWeight: FontWeight.bold),
                    ),
                  ],
                ),
              ],

              // Short Summary preview if completed
              if (video.isCompleted && video.shortSummary != null) ...[
                const SizedBox(height: 8),
                Text(
                  video.shortSummary!,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Colors.white60, fontSize: 12, height: 1.35),
                ),
              ],

              // Error banner if failed
              if (video.isFailed) ...[
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  decoration: BoxDecoration(
                    color: Colors.redAccent.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.error_outline_rounded, color: Colors.redAccent, size: 14),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          video.errorMessage ?? 'Analysis failed.',
                          style: const TextStyle(color: Colors.redAccent, fontSize: 11),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      InkWell(
                        onTap: () => _handleRetry(video.id),
                        child: const Text(
                          'Retry',
                          style: TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.bold),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Interactive Video Study Hub Screen
// ─────────────────────────────────────────────────────────────────────────────

class YouTubeStudyHubScreen extends ConsumerStatefulWidget {
  final String videoId;
  const YouTubeStudyHubScreen({super.key, required this.videoId});

  @override
  ConsumerState<YouTubeStudyHubScreen> createState() => _YouTubeStudyHubScreenState();
}

class _YouTubeStudyHubScreenState extends ConsumerState<YouTubeStudyHubScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  final TextEditingController _chatController = TextEditingController();
  final TextEditingController _transcriptSearchController = TextEditingController();
  String _transcriptSearch = '';
  bool _isAsking = false;
  int _summaryMode = 0; // 0 = Short, 1 = Medium, 2 = Detailed
  final Set<int> _flippedCards = {};
  final Map<int, String> _selectedAnswers = {};

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 5, vsync: this);
  }

  @override
  void dispose() {
    _tabController.dispose();
    _chatController.dispose();
    _transcriptSearchController.dispose();
    super.dispose();
  }

  Future<void> _handleAskQuestion() async {
    final q = _chatController.text.trim();
    if (q.isEmpty) return;

    setState(() => _isAsking = true);
    _chatController.clear();

    await YouTubeLearningNotifier.askQuestion(widget.videoId, q);
    if (mounted) {
      setState(() => _isAsking = false);
      ref.invalidate(videoChatHistoryProvider(widget.videoId));
    }
  }

  void _openTimestampInYouTube(String videoId, double seconds) async {
    final uri = Uri.parse('https://www.youtube.com/watch?v=$videoId&t=${seconds.toInt()}s');
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
  }

  @override
  Widget build(BuildContext context) {
    final videoAsync = ref.watch(selectedVideoProvider(widget.videoId));

    return Scaffold(
      backgroundColor: const Color(0xFF101116),
      appBar: AppBar(
        backgroundColor: const Color(0xFF181920),
        elevation: 0,
        title: videoAsync.when(
          data: (v) => Text(
            v?.title ?? 'Video Study Hub',
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
          loading: () => const Text('Loading Video...'),
          error: (_, __) => const Text('Study Hub'),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.open_in_new_rounded),
            tooltip: 'Open in YouTube',
            onPressed: () {
              final v = videoAsync.value;
              if (v != null) {
                launchUrl(Uri.parse(v.url), mode: LaunchMode.externalApplication);
              }
            },
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          isScrollable: true,
          indicatorColor: const Color(0xFFFF4757),
          labelColor: Colors.white,
          unselectedLabelColor: Colors.white54,
          tabAlignment: TabAlignment.start,
          tabs: const [
            Tab(icon: Icon(Icons.auto_stories_rounded, size: 18), text: 'Summary'),
            Tab(icon: Icon(Icons.subtitles_rounded, size: 18), text: 'Transcript'),
            Tab(icon: Icon(Icons.photo_library_rounded, size: 18), text: 'Slides & Visuals'),
            Tab(icon: Icon(Icons.school_rounded, size: 18), text: 'Study Kit'),
            Tab(icon: Icon(Icons.question_answer_rounded, size: 18), text: 'Ask Video (Q&A)'),
          ],
        ),
      ),
      body: videoAsync.when(
        data: (video) {
          if (video == null) {
            return const Center(child: Text('Video not found.'));
          }

          return TabBarView(
            controller: _tabController,
            children: [
              _buildSummaryTab(video),
              _buildTranscriptTab(video),
              _buildVisualFramesTab(video),
              _buildStudyKitTab(video),
              _buildChatTab(video),
            ],
          );
        },
        loading: () => const Center(
          child: CircularProgressIndicator(color: Color(0xFFFF4757)),
        ),
        error: (err, _) => Center(
          child: Text('Error: $err', style: const TextStyle(color: Colors.white54)),
        ),
      ),
    );
  }

  // ─── TAB 1: SUMMARIES & KEY POINTS ─────────────────────────────────────────

  Widget _buildSummaryTab(YouTubeVideoItem video) {
    String currentSummary = video.detailedSummary ?? video.mediumSummary ?? video.shortSummary ?? 'No summary available.';
    if (_summaryMode == 0 && video.shortSummary != null) currentSummary = video.shortSummary!;
    if (_summaryMode == 1 && video.mediumSummary != null) currentSummary = video.mediumSummary!;
    if (_summaryMode == 2 && video.detailedSummary != null) currentSummary = video.detailedSummary!;

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        // Mode Selector
        Container(
          padding: const EdgeInsets.all(4),
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.05),
            borderRadius: BorderRadius.circular(12),
          ),
          child: Row(
            children: [
              _buildModeOption(0, 'Short Summary'),
              _buildModeOption(1, 'Medium'),
              _buildModeOption(2, 'Detailed Notes'),
            ],
          ),
        ),
        const SizedBox(height: 16),

        // Summary Text Card
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.04),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: Colors.white12),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text(
                    'AI Summary (Local Ollama)',
                    style: TextStyle(color: Color(0xFF00CEC9), fontSize: 13, fontWeight: FontWeight.bold),
                  ),
                  IconButton(
                    icon: const Icon(Icons.copy_rounded, size: 16, color: Colors.white54),
                    onPressed: () {
                      Clipboard.setData(ClipboardData(text: currentSummary));
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(content: Text('Summary copied to clipboard!'), duration: Duration(seconds: 2)),
                      );
                    },
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                currentSummary,
                style: const TextStyle(color: Colors.white, fontSize: 14, height: 1.5),
              ),
            ],
          ),
        ),
        const SizedBox(height: 20),

        // Key Points Section
        if (video.keyPoints.isNotEmpty) ...[
          const Row(
            children: [
              Icon(Icons.lightbulb_outline_rounded, color: Colors.amber, size: 20),
              SizedBox(width: 8),
              Text('Key Takeaways & Points', style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
            ],
          ),
          const SizedBox(height: 10),
          ...video.keyPoints.map((pt) => Container(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.03),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: Colors.white10),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('•', style: TextStyle(color: Color(0xFFFF4757), fontSize: 18, fontWeight: FontWeight.bold)),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(pt, style: const TextStyle(color: Colors.white70, fontSize: 13, height: 1.4)),
                    ),
                  ],
                ),
              )),
        ],
      ],
    );
  }

  Widget _buildModeOption(int mode, String label) {
    final isSel = _summaryMode == mode;
    return Expanded(
      child: GestureDetector(
        onTap: () => setState(() => _summaryMode = mode),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 8),
          decoration: BoxDecoration(
            color: isSel ? const Color(0xFFFF4757) : Colors.transparent,
            borderRadius: BorderRadius.circular(10),
          ),
          child: Text(
            label,
            textAlign: TextAlign.center,
            style: TextStyle(
              color: isSel ? Colors.white : Colors.white60,
              fontSize: 12,
              fontWeight: isSel ? FontWeight.bold : FontWeight.normal,
            ),
          ),
        ),
      ),
    );
  }

  // ─── TAB 2: INTERACTIVE TRANSCRIPT ─────────────────────────────────────────

  Widget _buildTranscriptTab(YouTubeVideoItem video) {
    final segments = video.transcript.where((s) {
      if (_transcriptSearch.isEmpty) return true;
      return s.text.toLowerCase().contains(_transcriptSearch.toLowerCase());
    }).toList();

    return Column(
      children: [
        // Search bar
        Padding(
          padding: const EdgeInsets.all(16),
          child: TextField(
            controller: _transcriptSearchController,
            style: const TextStyle(color: Colors.white, fontSize: 13),
            onChanged: (val) => setState(() => _transcriptSearch = val.trim()),
            decoration: InputDecoration(
              hintText: 'Search transcript for keyword or concept...',
              hintStyle: const TextStyle(color: Colors.white38, fontSize: 12),
              prefixIcon: const Icon(Icons.search_rounded, color: Colors.white54, size: 18),
              suffixIcon: _transcriptSearch.isNotEmpty
                  ? IconButton(
                      icon: const Icon(Icons.clear, color: Colors.white54, size: 16),
                      onPressed: () {
                        _transcriptSearchController.clear();
                        setState(() => _transcriptSearch = '');
                      },
                    )
                  : null,
              filled: true,
              fillColor: Colors.white.withValues(alpha: 0.05),
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            ),
          ),
        ),

        // Transcript Items
        Expanded(
          child: segments.isEmpty
              ? const Center(child: Text('No transcript segments found.', style: TextStyle(color: Colors.white38)))
              : ListView.builder(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  itemCount: segments.length,
                  itemBuilder: (ctx, i) {
                    final seg = segments[i];
                    return Container(
                      margin: const EdgeInsets.only(bottom: 8),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.03),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: Colors.white10),
                      ),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          InkWell(
                            onTap: () => _openTimestampInYouTube(video.id, seg.start),
                            borderRadius: BorderRadius.circular(6),
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
                              decoration: BoxDecoration(
                                color: const Color(0xFF00CEC9).withValues(alpha: 0.15),
                                borderRadius: BorderRadius.circular(6),
                              ),
                              child: Text(
                                seg.timestampStr,
                                style: const TextStyle(
                                  color: Color(0xFF00CEC9),
                                  fontSize: 11,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              seg.text,
                              style: const TextStyle(color: Colors.white, fontSize: 13, height: 1.4),
                            ),
                          ),
                        ],
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  // ─── TAB 3: VISUAL FRAMES & SLIDES ─────────────────────────────────────────

  Widget _buildVisualFramesTab(YouTubeVideoItem video) {
    if (video.visualFrames.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.photo_library_outlined, size: 48, color: Colors.white.withValues(alpha: 0.2)),
              const SizedBox(height: 12),
              const Text(
                'No Visual Frames Captured',
                style: TextStyle(color: Colors.white70, fontSize: 14, fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 4),
              const Text(
                'Visual analysis runs automatically when video stream is accessible and a local vision model is installed in Ollama.',
                style: TextStyle(color: Colors.white38, fontSize: 12),
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      );
    }

    return ListView.builder(
      padding: const EdgeInsets.all(16),
      itemCount: video.visualFrames.length,
      itemBuilder: (ctx, idx) {
        final f = video.visualFrames[idx];
        final fullImgUrl = ApiConstants.baseUrl.replaceAll(RegExp(r'/$'), '') + f.imagePath;

        return Container(
          margin: const EdgeInsets.only(bottom: 16),
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.04),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: Colors.white12),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Image Thumbnail with timestamp
              ClipRRect(
                borderRadius: const BorderRadius.vertical(top: Radius.circular(16)),
                child: Stack(
                  children: [
                    Image.network(
                      fullImgUrl,
                      height: 180,
                      width: double.infinity,
                      fit: BoxFit.cover,
                      errorBuilder: (_, __, ___) => Container(
                        height: 180,
                        color: Colors.white10,
                        child: const Center(
                          child: Icon(Icons.image_not_supported_rounded, color: Colors.white38),
                        ),
                      ),
                    ),
                    Positioned(
                      bottom: 8,
                      right: 8,
                      child: InkWell(
                        onTap: () => _openTimestampInYouTube(video.id, f.timestamp.toDouble()),
                        borderRadius: BorderRadius.circular(6),
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                          decoration: BoxDecoration(
                            color: Colors.black.withValues(alpha: 0.8),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const Icon(Icons.play_arrow_rounded, color: Colors.white, size: 14),
                              const SizedBox(width: 2),
                              Text(
                                f.timestampStr,
                                style: const TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.bold),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),

              // Local Vision Observations
              Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        const Icon(Icons.visibility_rounded, color: Color(0xFF00CEC9), size: 16),
                        const SizedBox(width: 6),
                        Text(
                          'Visual Observations at ${f.timestampStr}',
                          style: const TextStyle(
                            color: Color(0xFF00CEC9),
                            fontSize: 12,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    Text(
                      f.description,
                      style: const TextStyle(color: Colors.white, fontSize: 13, height: 1.4),
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  // ─── TAB 4: STUDY KIT (FLASHCARDS & MCQS) ───────────────────────────────────

  Widget _buildStudyKitTab(YouTubeVideoItem video) {
    final kit = video.studyKit;
    final flashcards = kit?.flashcards ?? [];
    final mcqs = kit?.mcqs ?? [];
    final glossary = kit?.glossary ?? [];

    if (flashcards.isEmpty && mcqs.isEmpty && glossary.isEmpty) {
      return const Center(child: Text('No study kit generated for this video.'));
    }

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        // Flashcards Section
        if (flashcards.isNotEmpty) ...[
          const Row(
            children: [
              Icon(Icons.style_rounded, color: Color(0xFFFF9F43), size: 20),
              SizedBox(width: 8),
              Text('Interactive Flashcards', style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
            ],
          ),
          const SizedBox(height: 4),
          const Text('Tap any card to flip and reveal the answer.', style: TextStyle(color: Colors.white54, fontSize: 11)),
          const SizedBox(height: 10),
          SizedBox(
            height: 160,
            child: ListView.builder(
              scrollDirection: Axis.horizontal,
              itemCount: flashcards.length,
              itemBuilder: (ctx, i) {
                final fc = flashcards[i];
                final isFlipped = _flippedCards.contains(i);

                return GestureDetector(
                  onTap: () {
                    setState(() {
                      if (isFlipped) {
                        _flippedCards.remove(i);
                      } else {
                        _flippedCards.add(i);
                      }
                    });
                  },
                  child: Container(
                    width: 260,
                    margin: const EdgeInsets.only(right: 12),
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      gradient: isFlipped
                          ? const LinearGradient(colors: [Color(0xFF2C3E50), Color(0xFF34495E)])
                          : const LinearGradient(colors: [Color(0xFF6C5CE7), Color(0xFFa29bfe)]),
                      borderRadius: BorderRadius.circular(16),
                      boxShadow: [
                        BoxShadow(
                          color: (isFlipped ? Colors.black : const Color(0xFF6C5CE7)).withValues(alpha: 0.3),
                          blurRadius: 8,
                          offset: const Offset(0, 4),
                        ),
                      ],
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              isFlipped ? 'ANSWER' : 'QUESTION',
                              style: const TextStyle(color: Colors.white70, fontSize: 10, fontWeight: FontWeight.bold),
                            ),
                            const Icon(Icons.touch_app_rounded, color: Colors.white54, size: 14),
                          ],
                        ),
                        const Spacer(),
                        Text(
                          isFlipped ? fc.answer : fc.question,
                          style: const TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.bold, height: 1.3),
                          maxLines: 4,
                          overflow: TextOverflow.ellipsis,
                        ),
                        const Spacer(),
                        if (fc.timestamp != null)
                          Text('Timestamp: ${fc.timestamp}', style: const TextStyle(color: Colors.white60, fontSize: 10)),
                      ],
                    ),
                  ),
                );
              },
            ),
          ),
          const SizedBox(height: 24),
        ],

        // Practice MCQs Section
        if (mcqs.isNotEmpty) ...[
          const Row(
            children: [
              Icon(Icons.quiz_rounded, color: Color(0xFF00CEC9), size: 20),
              SizedBox(width: 8),
              Text('Practice Multiple Choice Questions', style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
            ],
          ),
          const SizedBox(height: 10),
          ...mcqs.asMap().entries.map((entry) {
            final idx = entry.key;
            final mcq = entry.value;
            final userChoice = _selectedAnswers[idx];
            final hasAnswered = userChoice != null;

            return Container(
              margin: const EdgeInsets.only(bottom: 16),
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.04),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: Colors.white12),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Q${idx + 1}: ${mcq.question}',
                    style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 12),
                  ...mcq.options.map((opt) {
                    final optLetter = opt.trim().split('.').first.trim().toUpperCase();
                    final isCorrectOpt = optLetter == mcq.answer.trim().toUpperCase();
                    final isUserPick = userChoice == optLetter;

                    Color optBg = Colors.white.withValues(alpha: 0.04);
                    Color optBorder = Colors.white10;

                    if (hasAnswered) {
                      if (isCorrectOpt) {
                        optBg = AppColors.success.withValues(alpha: 0.2);
                        optBorder = AppColors.success;
                      } else if (isUserPick) {
                        optBg = Colors.redAccent.withValues(alpha: 0.2);
                        optBorder = Colors.redAccent;
                      }
                    }

                    return GestureDetector(
                      onTap: hasAnswered
                          ? null
                          : () {
                              setState(() {
                                _selectedAnswers[idx] = optLetter;
                              });
                            },
                      child: Container(
                        margin: const EdgeInsets.only(bottom: 8),
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                        decoration: BoxDecoration(
                          color: optBg,
                          borderRadius: BorderRadius.circular(10),
                          border: Border.all(color: optBorder),
                        ),
                        child: Text(
                          opt,
                          style: TextStyle(
                            color: hasAnswered && isCorrectOpt ? AppColors.success : Colors.white,
                            fontSize: 13,
                          ),
                        ),
                      ),
                    );
                  }),
                  if (hasAnswered) ...[
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.05),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        'Explanation: ${mcq.explanation}',
                        style: const TextStyle(color: Colors.white70, fontSize: 12, height: 1.3),
                      ),
                    ),
                  ],
                ],
              ),
            );
          }),
        ],

        // Glossary Section
        if (glossary.isNotEmpty) ...[
          const SizedBox(height: 10),
          const Row(
            children: [
              Icon(Icons.menu_book_rounded, color: Color(0xFFE84393), size: 20),
              SizedBox(width: 8),
              Text('Key Vocabulary & Glossary', style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
            ],
          ),
          const SizedBox(height: 10),
          ...glossary.map((g) => Container(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.03),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: Colors.white10),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(g.term, style: const TextStyle(color: Color(0xFFE84393), fontSize: 13, fontWeight: FontWeight.bold)),
                    const SizedBox(height: 4),
                    Text(g.definition, style: const TextStyle(color: Colors.white70, fontSize: 12)),
                  ],
                ),
              )),
        ],
      ],
    );
  }

  // ─── TAB 5: ASK VIDEO (INTERACTIVE LOCAL AI Q&A) ───────────────────────────

  Widget _buildChatTab(YouTubeVideoItem video) {
    final chatHistoryAsync = ref.watch(videoChatHistoryProvider(widget.videoId));

    return Column(
      children: [
        // Notice banner
        Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          color: const Color(0xFF00CEC9).withValues(alpha: 0.1),
          child: const Row(
            children: [
              Icon(Icons.security_rounded, size: 14, color: Color(0xFF00CEC9)),
              SizedBox(width: 6),
              Expanded(
                child: Text(
                  'Local AI answers grounded in video transcript & visuals. No data sent to cloud.',
                  style: TextStyle(color: Color(0xFF00CEC9), fontSize: 11),
                ),
              ),
            ],
          ),
        ),

        // Chat History List
        Expanded(
          child: chatHistoryAsync.when(
            data: (chats) {
              if (chats.isEmpty) {
                return Center(
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 16),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.chat_bubble_outline_rounded, size: 44, color: Colors.white24),
                        const SizedBox(height: 10),
                        const Text(
                          'Ask any question about this video',
                          style: TextStyle(color: Colors.white70, fontSize: 14, fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 4),
                        const Text(
                          'ROSE retrieves relevant transcript timestamps and answers using your local Ollama model.',
                          style: TextStyle(color: Colors.white38, fontSize: 12),
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 14),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          alignment: WrapAlignment.center,
                          children: [
                            _buildQuickQuestionChip('What is the main summary?'),
                            _buildQuickQuestionChip('Give all important questions'),
                            _buildQuickQuestionChip('Explain key terms mentioned'),
                          ],
                        ),
                      ],
                    ),
                  ),
                );
              }

              return ListView.builder(
                padding: const EdgeInsets.all(16),
                itemCount: chats.length,
                itemBuilder: (ctx, i) {
                  final c = chats[i];
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      // Question Bubble
                      Align(
                        alignment: Alignment.centerRight,
                        child: Container(
                          margin: const EdgeInsets.only(bottom: 8, left: 40),
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: const Color(0xFFFF4757),
                            borderRadius: BorderRadius.circular(16),
                          ),
                          child: Text(
                            c.question,
                            style: const TextStyle(color: Colors.white, fontSize: 13),
                          ),
                        ),
                      ),

                      // Answer Bubble
                      Align(
                        alignment: Alignment.centerLeft,
                        child: Container(
                          margin: const EdgeInsets.only(bottom: 16, right: 30),
                          padding: const EdgeInsets.all(14),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.05),
                            borderRadius: BorderRadius.circular(16),
                            border: Border.all(color: Colors.white12),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                c.answer,
                                style: const TextStyle(color: Colors.white, fontSize: 13, height: 1.45),
                              ),
                              if (c.sources.isNotEmpty) ...[
                                const SizedBox(height: 10),
                                const Text(
                                  'Referenced Timestamps:',
                                  style: TextStyle(color: Colors.white54, fontSize: 10, fontWeight: FontWeight.bold),
                                ),
                                const SizedBox(height: 4),
                                Wrap(
                                  spacing: 6,
                                  children: c.sources.map((s) {
                                    return InkWell(
                                      onTap: () => _openTimestampInYouTube(video.id, s.seconds.toDouble()),
                                      child: Container(
                                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                        decoration: BoxDecoration(
                                          color: const Color(0xFF00CEC9).withValues(alpha: 0.15),
                                          borderRadius: BorderRadius.circular(6),
                                        ),
                                        child: Text(
                                          '▶ ${s.timestamp}',
                                          style: const TextStyle(color: Color(0xFF00CEC9), fontSize: 10, fontWeight: FontWeight.bold),
                                        ),
                                      ),
                                    );
                                  }).toList(),
                                ),
                              ],
                            ],
                          ),
                        ),
                      ),
                    ],
                  );
                },
              );
            },
            loading: () => const Center(child: CircularProgressIndicator(color: Color(0xFFFF4757))),
            error: (err, _) => Center(child: Text('Failed to load chat: $err')),
          ),
        ),

        // Floating Elevated Input Box
        SafeArea(
          top: false,
          child: Container(
            margin: const EdgeInsets.fromLTRB(14, 6, 14, 14),
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
            decoration: BoxDecoration(
              color: const Color(0xFF1E1F2A),
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.25),
                  blurRadius: 8,
                  offset: const Offset(0, 3),
                ),
              ],
            ),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _chatController,
                    style: const TextStyle(color: Colors.white, fontSize: 13),
                    onSubmitted: (_) => _handleAskQuestion(),
                    decoration: const InputDecoration(
                      hintText: 'Ask about this video...',
                      hintStyle: TextStyle(color: Colors.white38, fontSize: 12),
                      filled: false,
                      border: InputBorder.none,
                      contentPadding: EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton(
                  style: IconButton.styleFrom(
                    backgroundColor: const Color(0xFFFF4757),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                  icon: _isAsking
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                        )
                      : const Icon(Icons.send_rounded, color: Colors.white, size: 18),
                  onPressed: _isAsking ? null : _handleAskQuestion,
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildQuickQuestionChip(String text) {
    return InkWell(
      onTap: () {
        _chatController.text = text;
        _handleAskQuestion();
      },
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.05),
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: Colors.white12),
        ),
        child: Text(text, style: const TextStyle(color: Colors.white70, fontSize: 11)),
      ),
    );
  }
}
