import 'dart:async';
import 'dart:io';
import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_highlight/flutter_highlight.dart';
import 'package:flutter_highlight/themes/atom-one-dark.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:audioplayers/audioplayers.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:file_picker/file_picker.dart';
import 'package:speech_to_text/speech_to_text.dart';
import '../../../core/constants/app_constants.dart';
import 'package:path_provider/path_provider.dart';
import 'package:dio/dio.dart';
import 'package:open_file/open_file.dart';
import 'package:permission_handler/permission_handler.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/main_drawer.dart';
import '../widgets/typing_indicator.dart';
import '../widgets/animated_typing_markdown.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/utils/debug_logger.dart';
import '../providers/chat_provider.dart';
import '../models/chat_models.dart';
import '../../auth/providers/auth_provider.dart';
import '../../../shared/providers/wake_word_provider.dart';
import '../../expenses/screens/expenses_screen.dart' show expensesProvider, expenseSummaryProvider, expenseAnalyticsProvider;
import '../../medications/screens/medications_screen.dart' show medicationsProvider, adherenceProvider;
import '../../inventory/screens/inventory_screen.dart' show inventoryProvider;
import '../../timeline/screens/timeline_screen.dart' show unifiedTimelineProvider;
import '../../memory/screens/memory_screen.dart' show memoryProvider;

class ChatScreen extends ConsumerStatefulWidget {
  final String conversationId;
  final String? initialMessage;
  const ChatScreen({super.key, required this.conversationId, this.initialMessage});

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends ConsumerState<ChatScreen> {
  final _textController = TextEditingController();
  final _scrollController = ScrollController();
  final _speech = SpeechToText();
  final _tts = FlutterTts();
  bool _isRecording = false;
  bool _isSending = false;
  bool _showScrollDown = false;
  MessageModel? _replyingTo;
  String? _speakingMessageId;
  Timer? _sttRestartTimer; // For continuous dictation loop
  final Set<String> _completedMessageIds = {};
  bool _initialLoadCompleted = false;

  @override
  void initState() {
    super.initState();
    _setupTts();
    _scrollController.addListener(_onScroll);
    
    if (widget.initialMessage != null && widget.initialMessage!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _textController.text = widget.initialMessage!;
        _sendMessage();
      });
    }
  }

  void _onScroll() {
    if (!_scrollController.hasClients) return;
    final currentScroll = _scrollController.position.pixels;
    // In a reverse list, currentScroll is 0 at the bottom. 
    // We show the button if the user scrolls up (away from bottom) by > 200 pixels.
    final shouldShow = currentScroll > 200;
    if (shouldShow != _showScrollDown) {
      setState(() => _showScrollDown = shouldShow);
    }
  }

  Future<void> _setupTts() async {
    final user = ref.read(currentUserProvider);
    await _tts.setLanguage('en-US');
    await _tts.setSpeechRate(user?.voiceSpeed ?? 1.0);
    await _tts.setVolume(1.0);
    _tts.setCompletionHandler(() {
      if (mounted) setState(() => _speakingMessageId = null);
    });
  }

  @override
  void dispose() {
    _textController.dispose();
    _scrollController.dispose();
    _tts.stop();
    _sttRestartTimer?.cancel();
    _speech.cancel();
    try {
      ref.read(wakeWordAllowedProvider.notifier).state = true;
    } catch (_) {}
    super.dispose();
  }

  void _scrollToBottom({bool animate = true}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        if (animate) {
          _scrollController.animateTo(
            0.0,
            duration: const Duration(milliseconds: 300),
            curve: Curves.easeOut,
          );
        } else {
          _scrollController.jumpTo(0.0);
        }
      }
    });
  }

  Future<void> _sendMessage() async {
    final text = _textController.text.trim();
    if (text.isEmpty || _isSending) return;

    log.cht('CHAT: User sending message: "$text"');
    _textController.clear();
    
    // Auto-stop voice recording when sending
    if (_isRecording) {
      _sttRestartTimer?.cancel();
      await _speech.stop();
      if (mounted) setState(() => _isRecording = false);
      ref.read(wakeWordAllowedProvider.notifier).state = true;
    }
    
    // Capture reply info before clearing
    final replyToId = _replyingTo?.id;
    final replyToContent = _replyingTo?.content;
    
    setState(() {
      _isSending = true;
      _replyingTo = null;
    });

    try {
      await ref.read(messagesProvider(widget.conversationId).notifier).sendTextMessage(
        text,
        replyToId: replyToId,
        replyToContent: replyToContent,
      );
      _scrollToBottom(animate: true);
    } catch (e) {
      log.cht('CHAT: Send message error: $e');
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Failed to send message')));
      }
    } finally {
      if (mounted) setState(() => _isSending = false);
    }
  }

  Future<void> _toggleRecording() async {
    if (_isRecording) {
      log.cht('Chat: voice dictation STOPPED (mic OFF)');
      _sttRestartTimer?.cancel();
      await _speech.stop();
      if (mounted) setState(() => _isRecording = false);
      ref.read(wakeWordAllowedProvider.notifier).state = true;
      return;
    }

    log.cht('Chat: voice dictation STARTING (mic ON)');
    final status = await Permission.microphone.request();
    if (status != PermissionStatus.granted) {
      log.cht('Chat: microphone permission denied');
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Microphone permission required for dictation.')));
      }
      return;
    }

    ref.read(wakeWordAllowedProvider.notifier).state = false;
    // Allow time for the background wake word engine to release the mic
    await Future.delayed(const Duration(milliseconds: 300));

    bool available = false;
    try {
      available = await _speech.initialize(
        onError: (e) {
          log.cht('Chat STT error: $e');
          if (_isRecording && mounted) {
            _sttRestartTimer?.cancel();
            _sttRestartTimer = Timer(const Duration(milliseconds: 500), _restartDictation);
          }
        },
        onStatus: (s) {
          log.cht('Chat STT status: $s');
          if ((s == 'notListening' || s == 'done') && _isRecording && mounted) {
            _sttRestartTimer?.cancel();
            _sttRestartTimer = Timer(const Duration(milliseconds: 300), _restartDictation);
          }
        },
      );
    } catch (e) {
      log.err('Failed to initialize speech to text: $e');
    }
    
    if (!available) {
      log.cht('Chat STT not available');
      ref.read(wakeWordAllowedProvider.notifier).state = true;
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Speech recognition is not available.')));
      }
      return;
    }

    if (mounted) setState(() => _isRecording = true);
    await _startDictation();
  }

  Future<void> _startDictation() async {
    if (!_isRecording) return;
    if (!_speech.isAvailable) return;
    if (_speech.isListening) return;
    log.cht('Chat: speech.listen() started');
    await _speech.listen(
      listenOptions: SpeechListenOptions(
        listenMode: ListenMode.dictation,
        partialResults: true,
        cancelOnError: false,
        pauseFor: const Duration(seconds: 3),
      ),
      onResult: (result) {
        if (mounted && _isRecording) {
          setState(() {
            _textController.text = result.recognizedWords;
            _textController.selection = TextSelection.fromPosition(
              TextPosition(offset: _textController.text.length),
            );
          });
        }
      },
    );
  }

  Future<void> _restartDictation() async {
    if (!_isRecording || !mounted) return;
    await _startDictation();
  }

  void _showPreviousChatsDialog() {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => DraggableScrollableSheet(
        initialChildSize: 0.7,
        minChildSize: 0.5,
        maxChildSize: 0.95,
        builder: (_, controller) => GlassCard(
          margin: const EdgeInsets.all(16),
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.history_rounded, color: AppColors.rosePurple),
                  const SizedBox(width: 8),
                  Text('Previous Chats',
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
                  const Spacer(),
                  IconButton(
                    icon: const Icon(Icons.close_rounded),
                    onPressed: () => Navigator.pop(context),
                  ),
                ],
              ),
              const Divider(),
              Expanded(
                child: ref.watch(conversationsProvider).when(
                  loading: () => const Center(child: CircularProgressIndicator()),
                  error: (e, _) => Center(child: Text('Error: $e')),
                  data: (convs) {
                    if (convs.isEmpty) {
                      return const Center(child: Text('No previous chats'));
                    }
                    return ListView.builder(
                      controller: controller,
                      itemCount: convs.length,
                      itemBuilder: (ctx, i) {
                        final conv = convs[i];
                        return ListTile(
                          leading: Container(
                            width: 40, height: 40,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              gradient: conv.id == widget.conversationId
                                  ? AppColors.primaryGradient
                                  : null,
                              color: conv.id == widget.conversationId
                                  ? null
                                  : Colors.white10,
                            ),
                            child: Icon(
                              Icons.chat_bubble_rounded,
                              color: conv.id == widget.conversationId
                                  ? Colors.white
                                  : AppColors.darkTextSecondary,
                              size: 20,
                            ),
                          ),
                          title: Text(conv.title,
                            maxLines: 1, overflow: TextOverflow.ellipsis),
                          subtitle: conv.lastMessage != null
                              ? Text(conv.lastMessage!,
                                  maxLines: 1, overflow: TextOverflow.ellipsis)
                              : null,
                          trailing: PopupMenuButton<String>(
                            icon: const Icon(Icons.more_vert_rounded, size: 20),
                            itemBuilder: (_) => [
                              const PopupMenuItem(
                                value: 'rename',
                                child: Row(children: [
                                  Icon(Icons.edit_rounded, size: 18),
                                  SizedBox(width: 8),
                                  Text('Rename'),
                                ]),
                              ),
                              const PopupMenuItem(
                                value: 'delete',
                                child: Row(children: [
                                  Icon(Icons.delete_rounded, size: 18, color: AppColors.error),
                                  SizedBox(width: 8),
                                  Text('Delete', style: TextStyle(color: AppColors.error)),
                                ]),
                              ),
                            ],
                            onSelected: (action) async {
                              if (action == 'rename') {
                                _showRenameDialog(conv);
                              } else if (action == 'delete') {
                                await _deleteConversation(conv.id);
                              }
                            },
                          ),
                          onTap: () {
                            Navigator.pop(context);
                            if (conv.id != widget.conversationId) {
                              context.push('/chat/${conv.id}');
                            }
                          },
                        );
                      },
                    );
                  },
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _showRenameDialog(ConversationModel conv) {
    final ctrl = TextEditingController(text: conv.title);
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Rename Chat'),
        content: TextField(
          controller: ctrl,
          decoration: const InputDecoration(labelText: 'Chat Name'),
          autofocus: true,
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () async {
              final newTitle = ctrl.text.trim();
              if (newTitle.isNotEmpty) {
                await ref.read(conversationsProvider.notifier).renameConversation(conv.id, newTitle);
              }
              if (ctx.mounted) Navigator.pop(ctx);
              if (mounted) Navigator.pop(context);
            },
            child: const Text('Rename'),
          ),
        ],
      ),
    );
  }

  Future<void> _deleteConversation(String convId) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete Chat'),
        content: const Text('Are you sure you want to delete this chat? This cannot be undone.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete', style: TextStyle(color: AppColors.error)),
          ),
        ],
      ),
    );

    if (confirmed == true) {
      await ref.read(conversationsProvider.notifier).deleteConversation(convId);
      if (mounted) {
        Navigator.pop(context);
        if (convId == widget.conversationId) {
          context.go('/chat/main');
        }
      }
    }
  }

  Future<void> _pickFile() async {
    final result = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: ['pdf', 'doc', 'docx', 'ppt', 'pptx', 'txt'],
    );
    if (result == null || result.files.isEmpty) return;
    final file = File(result.files.first.path!);
    setState(() => _isSending = true);
    try {
      await ref.read(messagesProvider(widget.conversationId).notifier)
          .sendFileMessage(file, 'file');
      _scrollToBottom();
    } finally {
      if (mounted) setState(() => _isSending = false);
    }
  }

  Future<void> _pickImage() async {
    final picked = await ImagePicker().pickImage(source: ImageSource.gallery);
    if (picked == null) return;
    final file = File(picked.path);
    setState(() => _isSending = true);
    try {
      await ref.read(messagesProvider(widget.conversationId).notifier)
          .sendFileMessage(file, 'image');
      _scrollToBottom();
    } finally {
      if (mounted) setState(() => _isSending = false);
    }
  }

  String _cleanTextForTts(String text) {
    var clean = text.replaceAll(RegExp(r'[*_#`]'), '');
    clean = clean.replaceAll(RegExp(
      r'[\u{1F600}-\u{1F64F}\u{1F300}-\u{1F5FF}\u{1F680}-\u{1F6FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{1F900}-\u{1F9FF}\u{1FA70}-\u{1FAFF}]',
      unicode: true), '');
    return clean;
  }

  Future<void> _speakMessage(MessageModel msg) async {
    if (_speakingMessageId == msg.id) {
      await _tts.stop();
      setState(() => _speakingMessageId = null);
      return;
    }
    
    // Apply user voice settings
    final user = ref.read(currentUserProvider);
    if (user != null) {
      double rate = user.voiceSpeed * 0.5;
      await _tts.setSpeechRate(rate);
      await _tts.setVolume(1.0);
      
      if (user.voiceId != null) {
        double pitch = 1.0;
        if (user.voiceId == 'kokoro_en_us_2') {
          pitch = 1.3;
        }
        await _tts.setPitch(pitch);

        if (user.voiceId!.contains('en_gb') || user.voiceId!.contains('en_uk')) {
          await _tts.setLanguage('en-GB');
        } else if (user.voiceId!.contains('en_au')) {
          await _tts.setLanguage('en-AU');
        } else {
          await _tts.setLanguage('en-US');
        }
      }
    }

    await _tts.stop();
    setState(() => _speakingMessageId = msg.id);
    await _tts.speak(_cleanTextForTts(msg.content));
  }

  void _showExportDialog() {
    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      builder: (_) => GlassCard(
        margin: const EdgeInsets.all(16),
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Export Conversation',
              style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
            const SizedBox(height: 20),
            _ExportTile(
              icon: Icons.picture_as_pdf_rounded,
              label: 'Export as PDF',
              color: const Color(0xFFFF6B6B),
              onTap: () {
                Navigator.pop(context);
                _export(ExportFormat.pdf);
              },
            ),
            const SizedBox(height: 12),
            _ExportTile(
              icon: Icons.article_rounded,
              label: 'Export as DOCX',
              color: const Color(0xFF5B8DEF),
              onTap: () {
                Navigator.pop(context);
                _export(ExportFormat.docx);
              },
            ),
            const SizedBox(height: 12),
            _ExportTile(
              icon: Icons.slideshow_rounded,
              label: 'Export as PPT',
              color: const Color(0xFFFFD93D),
              onTap: () {
                Navigator.pop(context);
                _export(ExportFormat.pptx);
              },
            ),
            const SizedBox(height: 16),
          ],
        ),
      ),
    );
  }

  Future<void> _downloadAndOpen(String url) async {
    try {
      // Show loading snackbar
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Downloading file...'), duration: Duration(seconds: 1)),
      );

      final uri = Uri.parse(url);
      final filename = uri.pathSegments.last;
      
      Directory? dir;
      if (Platform.isAndroid) {
        dir = Directory('/storage/emulated/0/Download');
        if (!await dir.exists()) {
          dir = await getExternalStorageDirectory();
        }
      } else {
        dir = await getApplicationDocumentsDirectory();
      }
      
      final savePath = '${dir!.path}/$filename';

      // Download file directly
      await Dio().download(url, savePath);

      // Open the downloaded file
      final result = await OpenFile.open(savePath);
      if (result.type != ResultType.done && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open file: ${result.message}')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Download failed: $e')),
        );
      }
    }
  }

  Future<void> _export(ExportFormat format) async {
    try {
      final url = await ref.read(messagesProvider(widget.conversationId).notifier)
          .exportConversation(format);
      if (mounted) {
        await _downloadAndOpen(url);
      }
    } catch (_) {}
  }

  Future<void> _exportMessage(String messageId, ExportFormat format) async {
    try {
      final url = await ref.read(messagesProvider(widget.conversationId).notifier)
          .exportConversation(format, messageId: messageId);
      if (mounted) {
        await _downloadAndOpen(url);
      }
    } catch (_) {}
  }

  void _handleIntent(String intent) async {
    switch (intent) {
      case 'hurry':
        context.push('/hurry');
        break;
      case 'news':
        context.push('/news');
        break;
      case 'phone':
        // A simple fallback if the user asks to call someone but we don't have direct caller setup yet
        final uri = Uri.parse('tel:');
        if (await canLaunchUrl(uri)) {
          await launchUrl(uri);
        }
        break;
      case 'media':
        // A simple fallback to open youtube
        final uri = Uri.parse('https://www.youtube.com');
        if (await canLaunchUrl(uri)) {
          await launchUrl(uri);
        }
        break;
      case 'task':
        ref.invalidate(unifiedTimelineProvider);
        _showToast(intent);
        break;
      case 'expense':
        ref.invalidate(expensesProvider);
        ref.invalidate(expenseSummaryProvider);
        ref.invalidate(expenseAnalyticsProvider);
        _showToast(intent);
        break;
      case 'medication':
        ref.invalidate(medicationsProvider);
        ref.invalidate(adherenceProvider);
        ref.invalidate(unifiedTimelineProvider);
        _showToast(intent);
        break;
      case 'inventory':
        ref.invalidate(inventoryProvider);
        _showToast(intent);
        break;
      case 'timeline':
        ref.invalidate(unifiedTimelineProvider);
        _showToast(intent);
        break;
      case 'memory':
        ref.invalidate(memoryProvider);
        _showToast(intent);
        break;
      case 'calendar':
      case 'shopping':
      case 'bill':
        // These are StatefulWidgets or don't have cached providers to invalidate, 
        // they fetch on initState.
        _showToast(intent);
        break;
    }
  }

  void _showToast(String intent) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('Saved to your ${intent}s!'),
        duration: const Duration(seconds: 2),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<AsyncValue<String>>(chatIntentProvider, (previous, next) {
      if (next.hasValue && next.value != null && next.value!.isNotEmpty) {
        _handleIntent(next.value!);
      }
    });

    ref.listen(messagesProvider(widget.conversationId), (previous, next) {
      if (next.hasValue && next.value != null) {
        final prevLen = previous?.value?.length ?? 0;
        final nextLen = next.value!.length;
        if (prevLen != nextLen) {
          final isInitialLoad = !_scrollController.hasClients || _scrollController.position.maxScrollExtent == 0;
          _scrollToBottom(animate: !isInitialLoad);
        }
        
        if (nextLen > 0) {
          final user = ref.read(currentUserProvider);
          final chatNotifier = ref.read(messagesProvider(widget.conversationId).notifier);
          // Only read aloud if we are actively sending/replying (_isSending is true)
          // This prevents it from reading aloud the last message when just opening the chat.
          if (user?.readAloudReply == true && !chatNotifier.isStreaming && _isSending) {
            final newMsg = next.value!.last;
            final prevMsg = previous?.value?.lastOrNull;
            
            // Only speak if this is a newly finalized AI message 
            // (during streaming, the ID stays as the local UUID, then it swaps to the backend ID)
            if (newMsg.role == MessageRole.assistant && 
                newMsg.content.isNotEmpty && 
                newMsg.id != prevMsg?.id) {
              _speakMessage(newMsg);
            }
          }
        }
      }
    });

    final messagesAsync = ref.watch(messagesProvider(widget.conversationId));
    final chatNotifier = ref.read(messagesProvider(widget.conversationId).notifier);
    // Wire the live-scroll hook: keep the list pinned to the bottom while
    // tokens stream in (only when the user hasn't scrolled away).
    chatNotifier.onStreamScroll = () {
      if (!_scrollController.hasClients) return;
      if (_scrollController.position.pixels < 120) {
        _scrollToBottom(animate: false);
      }
    };
    final conversations = ref.watch(conversationsProvider).value ?? [];
    final conversation = conversations.firstWhere(
      (c) => c.id == widget.conversationId,
      orElse: () => ConversationModel(
        id: widget.conversationId,
        title: 'Chat',
        createdAt: DateTime.now(),
        updatedAt: DateTime.now(),
      ),
    );
    final user = ref.watch(currentUserProvider);
    final aiName = user?.aiName ?? 'Rose';

    return Scaffold(
      drawer: const MainDrawer(),
      body: AnimatedGradientBackground(
        child: Column(
          children: [
            // App bar
            SafeArea(
              bottom: false,
              child: _buildAppBar(context, conversation, aiName),
            ),

            // Messages
            Expanded(
              child: messagesAsync.when(
                loading: () => const Center(child: CircularProgressIndicator()),
                error: (e, _) => Center(child: Text('Error: $e')),
                data: (messages) {
                  if (!_initialLoadCompleted && messages.isNotEmpty) {
                    for (final m in messages) {
                      _completedMessageIds.add(m.id);
                    }
                    _initialLoadCompleted = true;
                  }

                  if (messages.isEmpty) {
                    return _buildWelcomeState(context, aiName);
                  }

                  final hasActivePlaceholder = messages.any(
                    (m) => m.role == MessageRole.assistant && (m.content == '…' || m.content.isEmpty),
                  );
                  final showTypingIndicator = _isSending && chatNotifier.streamingText.isEmpty && !hasActivePlaceholder;

                  return Stack(
                    children: [
                      ListView.builder(
                        controller: _scrollController,
                        reverse: true, // Auto-scrolls to bottom correctly
                        padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
                        itemCount: messages.length + (showTypingIndicator ? 1 : 0),
                        itemBuilder: (context, index) {
                          // Since reverse is true, index 0 is the newest item (at the bottom)
                          final reversedIndex = messages.length - 1 - index + (showTypingIndicator ? 1 : 0);
                          
                          if (showTypingIndicator && index == 0) {
                            return const TypingIndicator().animate().fadeIn(duration: 300.ms);
                          }
                          
                          final messageIndex = reversedIndex;
                          final msg = messages[messageIndex];
                          final isStreaming = chatNotifier.isStreaming && msg.id == chatNotifier.streamingAiId;
                          final shouldAnimate = !_completedMessageIds.contains(msg.id) && msg.role != MessageRole.user;

                          return _MessageBubble(
                            message: msg,
                            aiName: aiName,
                            isSpeaking: _speakingMessageId == msg.id,
                            shouldAnimateTyping: shouldAnimate,
                            isStreaming: isStreaming,
                            onTypingComplete: () => setState(() => _completedMessageIds.add(msg.id)),
                            onType: () {
                              if (_scrollController.hasClients && _scrollController.position.pixels < 120) {
                                _scrollToBottom(animate: false);
                              }
                            },
                            onReply: (m) => setState(() => _replyingTo = m),
                            onSpeak: _speakMessage,
                            onExport: (fmt) => _exportMessage(msg.id, fmt),
                          ).animate(delay: (index * 20).ms).fadeIn(duration: 300.ms);
                        },
                      ),
                      if (_showScrollDown)
                        Positioned(
                          bottom: 16,
                          right: 16,
                          child: FloatingActionButton.small(
                            onPressed: () => _scrollToBottom(animate: true),
                            backgroundColor: AppColors.rosePurple,
                            child: const Icon(Icons.keyboard_double_arrow_down_rounded, color: Colors.white),
                          ).animate().scale(duration: 200.ms),
                        ),
                    ],
                  );
                },
              ),
            ),

            // Reply preview
            if (_replyingTo != null) _buildReplyPreview(),

            // Input bar
            _buildInputBar(),
          ],
        ),
      ),
    );
  }

  Widget _buildAppBar(BuildContext context, ConversationModel conv, String aiName) {
    return GlassCard(
      margin: const EdgeInsets.fromLTRB(12, 8, 12, 0),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 8),
      borderRadius: 20,
      child: Row(
        children: [
          Builder(
            builder: (ctx) => IconButton(
              onPressed: () => Scaffold.of(ctx).openDrawer(),
              icon: const Icon(Icons.menu_rounded, size: 22),
            ),
          ),
          Container(
            width: 36,
            height: 36,
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              gradient: AppColors.roseGradient,
            ),
            child: const Icon(Icons.auto_awesome, size: 16, color: Colors.white),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(conv.title,
                  style: Theme.of(context).textTheme.titleSmall
                    ?.copyWith(fontWeight: FontWeight.w600),
                  maxLines: 1, overflow: TextOverflow.ellipsis),
                Row(
                  children: [
                    Container(
                      width: 6, height: 6,
                      decoration: const BoxDecoration(
                        shape: BoxShape.circle, color: AppColors.success),
                    ),
                    const SizedBox(width: 4),
                    Flexible(
                      child: Text('$aiName is ready',
                        style: Theme.of(context).textTheme.labelSmall
                          ?.copyWith(color: AppColors.success),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          PopupMenuButton<String>(
            icon: Container(
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: AppColors.roseCyan.withValues(alpha: 0.12),
                border: Border.all(color: AppColors.roseCyan.withValues(alpha: 0.35), width: 1.2),
              ),
              child: const Icon(Icons.widgets_rounded, size: 18, color: AppColors.roseCyan),
            ),
            tooltip: 'Options',
            onSelected: (value) async {
              switch (value) {
                case 'new_chat':
                  try {
                    final conv = await ref.read(conversationsProvider.notifier).createConversation();
                    if (context.mounted) context.push('/chat/${conv.id}');
                  } catch (_) {
                    if (context.mounted) context.push('/chat/main');
                  }
                  break;
                case 'previous_chats':
                  _showPreviousChatsDialog();
                  break;
                case 'export':
                  _showExportDialog();
                  break;
                case 'hurry':
                  context.push('/hurry');
                  break;
              }
            },
            itemBuilder: (_) => [
              const PopupMenuItem(
                height: 36,
                value: 'new_chat',
                child: Row(children: [
                  Icon(Icons.add_circle_outline_rounded, size: 20),
                  SizedBox(width: 12),
                  Text('New Chat'),
                ]),
              ),
              const PopupMenuItem(
                height: 36,
                value: 'previous_chats',
                child: Row(children: [
                  Icon(Icons.history_rounded, size: 20),
                  SizedBox(width: 12),
                  Text('Previous Chats'),
                ]),
              ),
              const PopupMenuDivider(height: 12),
              const PopupMenuItem(
                height: 36,
                value: 'export',
                child: Row(children: [
                  Icon(Icons.ios_share_rounded, size: 20),
                  SizedBox(width: 12),
                  Text('Export Chat'),
                ]),
              ),
              const PopupMenuDivider(height: 12),
              const PopupMenuItem(
                height: 36,
                value: 'hurry',
                child: Row(children: [
                  Icon(Icons.bolt_rounded, size: 20, color: Colors.amber),
                  SizedBox(width: 12),
                  Text('Hurry Mode'),
                ]),
              ),
            ],
          ),
          IconButton(
            onPressed: () {
              log.btn('Chat: Voice Call button pressed → /call/${conv.id}');
              ref.read(wakeWordAllowedProvider.notifier).state = false;
              context.push('/call/${conv.id}');
            },
            icon: const Icon(Icons.phone_in_talk_rounded, size: 22, color: AppColors.roseBlue),
            tooltip: 'Voice Call',
          ),
        ],
      ),
    );
  }

  Widget _buildWelcomeState(BuildContext context, String aiName) {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Container(
            width: 80,
            height: 80,
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              gradient: AppColors.roseGradient,
            ),
            child: const Icon(Icons.auto_awesome, size: 36, color: Colors.white),
          ),
          const SizedBox(height: 20),
          Text('Hello! I\'m $aiName',
            style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          Text('Ask me anything, or try a voice call!',
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: Theme.of(context).colorScheme.onSurface.withValues(alpha: 0.6))),
        ],
      ).animate().fadeIn(delay: 200.ms).scale(
        begin: const Offset(0.9, 0.9), end: const Offset(1, 1)),
    );
  }

  Widget _buildReplyPreview() {
    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        color: AppColors.rosePurple.withValues(alpha: 0.1),
        border: const Border(left: BorderSide(color: AppColors.rosePurple, width: 3)),
      ),
      child: Row(
        children: [
          Expanded(
            child: Text(
              'Replying to: ${_replyingTo!.content}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 12, color: AppColors.rosePurple),
            ),
          ),
          IconButton(
            icon: const Icon(Icons.close_rounded, size: 16),
            padding: EdgeInsets.zero,
            onPressed: () => setState(() => _replyingTo = null),
          ),
        ],
      ),
    );
  }

  Widget _buildInputBar() {
    final chatNotifier = ref.read(messagesProvider(widget.conversationId).notifier);

    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 4, 12, 6),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            GlassCard(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
              borderRadius: 24,
              child: Row(
                children: [
                  // Attachment
                  PopupMenuButton<String>(
                    icon: const Icon(Icons.attach_file_rounded, size: 22),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    onSelected: (v) {
                      if (v == 'image') _pickImage();
                      if (v == 'file') _pickFile();
                    },
                    itemBuilder: (_) => [
                      const PopupMenuItem(value: 'image',
                        child: Row(children: [
                          Icon(Icons.image_outlined, size: 18),
                          SizedBox(width: 8), Text('Image'),
                        ])),
                      const PopupMenuItem(value: 'file',
                        child: Row(children: [
                          Icon(Icons.attach_file, size: 18),
                          SizedBox(width: 8), Text('File / PDF / PPT'),
                        ])),
                    ],
                  ),

                  // Voice Button (shifted to the left)
                  GestureDetector(
                    onTap: _toggleRecording,
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 200),
                      width: 40,
                      height: 40,
                      margin: const EdgeInsets.only(right: 8),
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        gradient: _isRecording ? AppColors.roseGradient : null,
                        color: _isRecording ? null : Colors.transparent,
                      ),
                      child: Icon(
                        _isRecording ? Icons.mic_rounded : Icons.mic_none_rounded,
                        color: _isRecording ? Colors.white : (Theme.of(context).brightness == Brightness.dark ? Colors.white70 : Colors.black54),
                        size: 22,
                      ),
                    ),
                  ),

                  // Text input
                  Expanded(
                    child: TextField(
                      controller: _textController,
                      maxLines: 4,
                      minLines: 1,
                      textInputAction: TextInputAction.send,
                      onSubmitted: (_) => _sendMessage(),
                      decoration: const InputDecoration(
                        hintText: 'Message ROSE...',
                        border: InputBorder.none,
                        enabledBorder: InputBorder.none,
                        focusedBorder: InputBorder.none,
                        filled: false,
                        contentPadding: EdgeInsets.symmetric(horizontal: 0, vertical: 8),
                      ),
                    ),
                  ),
                  const SizedBox(width: 4),

                  // Send / Stop button
                  GestureDetector(
                    onTap: () {
                      if (_isSending) {
                        chatNotifier.stopReply();
                        setState(() => _isSending = false);
                      } else {
                        _sendMessage();
                      }
                    },
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 200),
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: _isSending ? Colors.transparent : null,
                        border: _isSending ? Border.all(color: AppColors.rosePink, width: 2) : null,
                        gradient: _isSending ? null : AppColors.primaryGradient,
                      ),
                      child: Icon(
                        _isSending ? Icons.stop_rounded : Icons.send_rounded,
                        color: _isSending ? AppColors.rosePink : Colors.white,
                        size: 20,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 3),
            Text(
              'Rose is AI and can make mistakes.',
              style: TextStyle(
                fontSize: 10.5,
                color: Theme.of(context).brightness == Brightness.dark
                    ? Colors.white38
                    : Colors.black38,
                letterSpacing: 0.1,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  final MessageModel message;
  final String aiName;
  final bool isSpeaking;
  final bool shouldAnimateTyping;
  final bool isStreaming;
  final VoidCallback? onTypingComplete;
  final VoidCallback? onType;
  final Function(MessageModel) onReply;
  final Function(MessageModel) onSpeak;
  final Function(ExportFormat) onExport;

  const _MessageBubble({
    required this.message,
    required this.aiName,
    required this.isSpeaking,
    this.shouldAnimateTyping = false,
    this.isStreaming = false,
    this.onTypingComplete,
    this.onType,
    required this.onReply,
    required this.onSpeak,
    required this.onExport,
  });

  bool get isUser => message.role == MessageRole.user;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Row(
        mainAxisAlignment: isUser ? MainAxisAlignment.end : MainAxisAlignment.start,
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          if (!isUser) ...[
            Container(
              width: 30,
              height: 30,
              decoration: const BoxDecoration(
                shape: BoxShape.circle,
                gradient: AppColors.roseGradient,
              ),
              child: const Icon(Icons.auto_awesome, size: 14, color: Colors.white),
            ),
            const SizedBox(width: 8),
          ],

          Flexible(
            child: GestureDetector(
              onLongPress: () => _showMessageActions(context),
              child: Column(
                crossAxisAlignment: isUser ? CrossAxisAlignment.end : CrossAxisAlignment.start,
                children: [
                  // Reply reference
                  if (message.replyToContent != null)
                    Container(
                      margin: const EdgeInsets.only(bottom: 4),
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(10),
                        color: AppColors.rosePurple.withValues(alpha: 0.1),
                        border: const Border(
                          left: BorderSide(color: AppColors.rosePurple, width: 3)),
                      ),
                      child: Text(message.replyToContent!,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          fontSize: 11, color: AppColors.rosePurple)),
                    ),

                  // Message bubble
                  ClipRRect(
                    borderRadius: BorderRadius.only(
                      topLeft: const Radius.circular(18),
                      topRight: const Radius.circular(18),
                      bottomLeft: Radius.circular(isUser ? 18 : 4),
                      bottomRight: Radius.circular(isUser ? 4 : 18),
                    ),
                    child: BackdropFilter(
                      filter: ImageFilter.blur(sigmaX: 20, sigmaY: 20),
                      child: Container(
                        constraints: BoxConstraints(
                          maxWidth: MediaQuery.of(context).size.width * (isUser ? 0.78 : 0.85)),
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                        decoration: BoxDecoration(
                          gradient: isUser 
                              ? LinearGradient(
                                  colors: [
                                    const Color(0xFF5B8DEF).withValues(alpha: 0.7), 
                                    const Color(0xFF9B7FE8).withValues(alpha: 0.7)
                                  ]) 
                              : null,
                          color: isUser ? null : (isDark ? AppColors.darkGlass : AppColors.lightGlass),
                          border: isUser ? null : Border.all(color: isDark ? AppColors.darkGlassBorder : AppColors.lightGlassBorder),
                        ),
                        child: _buildMessageContent(context, isDark),
                      ),
                    ),
                  ),

                  // Actions row
                  _buildActionsRow(context, isDark),
                ],
              ),
            ),
          ),

          if (isUser) const SizedBox(width: 8),
        ],
      ),
    );
  }

  Widget _buildMessageContent(BuildContext context, bool isDark) {
    // Code block detection
    if (!isUser && message.content.contains('```')) {
      return _buildCodeContent(context, isDark);
    }

    if (message.type == MessageType.voice) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _AudioMessageWidget(message: message, isUser: isUser, isDark: isDark),
          const SizedBox(height: 8),
          Text(message.content,
            style: TextStyle(
              color: isUser ? Colors.white : (isDark ? Colors.white : Colors.black87),
              fontSize: 14,
              fontStyle: FontStyle.italic,
            )),
        ],
      );
    }
    
    if (message.type == MessageType.image) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _ImageMessageWidget(message: message, isUser: isUser, isDark: isDark),
          if (!isUser && message.content.isNotEmpty) const SizedBox(height: 8),
          if (!isUser && message.content.isNotEmpty) Text(message.content, style: TextStyle(color: isUser ? Colors.white : (isDark ? Colors.white : Colors.black87), fontSize: 14)),
        ],
      );
    }
    
    if (message.type == MessageType.file) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _FileMessageWidget(message: message, isUser: isUser, isDark: isDark),
          if (!isUser && message.content.isNotEmpty) const SizedBox(height: 8),
          if (!isUser && message.content.isNotEmpty) Text(message.content, style: TextStyle(color: isUser ? Colors.white : (isDark ? Colors.white : Colors.black87), fontSize: 14)),
        ],
      );
    }

    if (!isUser) {
      if (message.content == '…' || message.content.isEmpty) {
        return const InlineTypingIndicator();
      }

      if (message.content.contains('```') && !shouldAnimateTyping) {
        return _buildCodeContent(context, isDark);
      }

      final moduleAction = _buildModuleShortcut(context, isDark);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          AnimatedTypingMarkdown(
            text: message.content,
            animate: shouldAnimateTyping,
            isStreaming: isStreaming,
            onTapLink: (text, href, title) => _handleLinkTap(context, href),
            styleSheet: _buildMarkdownStyleSheet(context, isDark),
            onType: onType,
            onTypingComplete: onTypingComplete,
          ),
          if (moduleAction != null) ...[
            const SizedBox(height: 10),
            moduleAction,
          ],
        ],
      );
    }

    return Text(
      message.content,
      style: const TextStyle(color: Colors.white, fontSize: 14, height: 1.5),
    );
  }

  Widget _buildCodeContent(BuildContext context, bool isDark) {
    final parts = message.content.split(RegExp(r'```(?:[a-zA-Z0-9]+)?\n?'));
    final moduleAction = _buildModuleShortcut(context, isDark);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (int i = 0; i < parts.length; i++) ...[
          if (i.isOdd) ...[
            // Code block
            ClipRRect(
              borderRadius: BorderRadius.circular(8),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                    color: const Color(0xFF1E2030),
                    child: Row(
                      children: [
                        const Icon(Icons.code_rounded, size: 14, color: Colors.white54),
                        const SizedBox(width: 6),
                        const Text('Code', style: TextStyle(color: Colors.white54, fontSize: 12)),
                        const Spacer(),
                        GestureDetector(
                          onTap: () => Clipboard.setData(ClipboardData(text: parts[i])),
                          child: const Row(children: [
                            Icon(Icons.copy_rounded, size: 14, color: Colors.white54),
                            SizedBox(width: 4),
                            Text('Copy', style: TextStyle(color: Colors.white54, fontSize: 12)),
                          ]),
                        ),
                      ],
                    ),
                  ),
                  HighlightView(
                    parts[i].trim(),
                    language: 'dart',
                    theme: atomOneDarkTheme,
                    padding: const EdgeInsets.all(12),
                    textStyle: const TextStyle(fontFamily: 'monospace', fontSize: 12),
                  ),
                ],
              ),
            ),
          ] else if (parts[i].trim().isNotEmpty) ...[
            MarkdownBody(
              data: parts[i],
              onTapLink: (text, href, title) => _handleLinkTap(context, href),
              styleSheet: _buildMarkdownStyleSheet(context, isDark),
            ),
          ],
        ],
        if (moduleAction != null) ...[
          const SizedBox(height: 10),
          moduleAction,
        ],
      ],
    );
  }

  MarkdownStyleSheet _buildMarkdownStyleSheet(BuildContext context, bool isDark) {
    final theme = Theme.of(context);
    final baseStyle = TextStyle(
      fontSize: 14.5,
      height: 1.55,
      letterSpacing: 0.1,
      color: isDark ? Colors.white.withValues(alpha: 0.95) : const Color(0xFF1E293B),
    );

    return MarkdownStyleSheet.fromTheme(theme).copyWith(
      p: baseStyle,
      pPadding: const EdgeInsets.only(bottom: 6),
      h1: TextStyle(
        fontSize: 18,
        fontWeight: FontWeight.w700,
        height: 1.4,
        letterSpacing: -0.3,
        color: isDark ? Colors.white : const Color(0xFF0F172A),
      ),
      h1Padding: const EdgeInsets.only(top: 8, bottom: 6),
      h2: TextStyle(
        fontSize: 16,
        fontWeight: FontWeight.w700,
        height: 1.4,
        letterSpacing: -0.2,
        color: isDark ? Colors.white : const Color(0xFF0F172A),
      ),
      h2Padding: const EdgeInsets.only(top: 6, bottom: 4),
      h3: TextStyle(
        fontSize: 15,
        fontWeight: FontWeight.w600,
        height: 1.35,
        color: isDark ? Colors.white : const Color(0xFF1E293B),
      ),
      h3Padding: const EdgeInsets.only(top: 4, bottom: 4),
      strong: TextStyle(
        fontWeight: FontWeight.w700,
        color: isDark ? Colors.white : const Color(0xFF0F172A),
      ),
      em: TextStyle(
        fontStyle: FontStyle.italic,
        color: isDark ? Colors.white.withValues(alpha: 0.8) : const Color(0xFF475569),
      ),
      listBullet: TextStyle(
        fontSize: 14,
        fontWeight: FontWeight.w700,
        color: isDark ? AppColors.rosePurple : AppColors.roseBlue,
      ),
      listBulletPadding: const EdgeInsets.only(right: 8, top: 1),
      listIndent: 22.0,
      blockSpacing: 8.0,
      blockquote: TextStyle(
        fontSize: 13.5,
        height: 1.45,
        fontStyle: FontStyle.italic,
        color: isDark ? Colors.white.withValues(alpha: 0.85) : const Color(0xFF475569),
      ),
      blockquotePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      blockquoteDecoration: BoxDecoration(
        color: isDark ? Colors.white.withValues(alpha: 0.05) : const Color(0xFFF1F5F9),
        border: Border(
          left: BorderSide(
            color: isDark ? AppColors.rosePurple : AppColors.roseBlue,
            width: 3.5,
          ),
        ),
        borderRadius: BorderRadius.circular(6),
      ),
      code: TextStyle(
        fontFamily: 'monospace',
        fontSize: 12.5,
        backgroundColor: isDark ? const Color(0x33FFFFFF) : const Color(0x15000000),
        color: isDark ? const Color(0xFFE2E8F0) : const Color(0xFF0F172A),
      ),
      codeblockPadding: const EdgeInsets.all(10),
      codeblockDecoration: BoxDecoration(
        color: isDark ? const Color(0xFF1E2030) : const Color(0xFFF1F5F9),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: isDark ? Colors.white12 : Colors.black12,
        ),
      ),
      horizontalRuleDecoration: BoxDecoration(
        border: Border(
          top: BorderSide(
            color: isDark ? Colors.white12 : Colors.black12,
            width: 1,
          ),
        ),
      ),
    );
  }

  void _handleLinkTap(BuildContext context, String? href) {
    if (href == null || href.isEmpty) return;
    if (href.startsWith('/') || href.startsWith('rose://')) {
      final route = href.replaceFirst('rose://', '/');
      try {
        context.push(route);
        return;
      } catch (_) {}
    }
    final uri = Uri.tryParse(href);
    if (uri != null) {
      launchUrl(uri, mode: LaunchMode.externalApplication);
    }
  }

  Widget? _buildModuleShortcut(BuildContext context, bool isDark) {
    if (isUser) return null;
    final contentLower = message.content.toLowerCase();

    // Check for tasks / timeline
    final isTaskRelated = contentLower.contains('pending task') ||
        contentLower.contains('active task') ||
        contentLower.contains('in your timeline') ||
        contentLower.contains('task(s)');

    if (isTaskRelated) {
      return _buildShortcutChip(
        context: context,
        isDark: isDark,
        icon: Icons.view_timeline_rounded,
        label: 'Open Timeline',
        hint: 'View or edit full task schedule',
        color: AppColors.rosePurple,
        onTap: () => context.push('/timeline'),
      );
    }

    // Check for medications
    final isMedRelated = contentLower.contains('medication(') ||
        contentLower.contains('active medication') ||
        contentLower.contains('pending medication') ||
        contentLower.contains('dosage') ||
        contentLower.contains('take with water');

    if (isMedRelated) {
      return _buildShortcutChip(
        context: context,
        isDark: isDark,
        icon: Icons.medication_rounded,
        label: 'Open Medications',
        hint: 'View adherence & log doses',
        color: AppColors.roseCyan,
        onTap: () => context.push('/medications'),
      );
    }

    // Check for bills
    final isBillRelated = contentLower.contains('unpaid bill') ||
        contentLower.contains('upcoming bill') ||
        contentLower.contains('bill(s)');

    if (isBillRelated) {
      return _buildShortcutChip(
        context: context,
        isDark: isDark,
        icon: Icons.receipt_long_rounded,
        label: 'View Bills',
        hint: 'Check due dates & mark paid',
        color: AppColors.roseAmber,
        onTap: () => context.push('/bills'),
      );
    }

    // Check for expenses
    final isExpenseRelated = contentLower.contains('total expense') ||
        contentLower.contains('recent expense') ||
        contentLower.contains('spent ₹') ||
        contentLower.contains('spent \$') ||
        contentLower.contains('expense(s)');

    if (isExpenseRelated) {
      return _buildShortcutChip(
        context: context,
        isDark: isDark,
        icon: Icons.account_balance_wallet_rounded,
        label: 'Open Expenses',
        hint: 'View expense breakdown',
        color: AppColors.roseBlue,
        onTap: () => context.push('/expenses'),
      );
    }

    return null;
  }

  Widget _buildShortcutChip({
    required BuildContext context,
    required bool isDark,
    required IconData icon,
    required String label,
    required String hint,
    required Color color,
    required VoidCallback onTap,
  }) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
          decoration: BoxDecoration(
            color: color.withValues(alpha: isDark ? 0.14 : 0.08),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(
              color: color.withValues(alpha: isDark ? 0.35 : 0.25),
              width: 1,
            ),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                padding: const EdgeInsets.all(5),
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.2),
                  shape: BoxShape.circle,
                ),
                child: Icon(icon, size: 14, color: color),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      label,
                      style: TextStyle(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w700,
                        color: isDark ? Colors.white : const Color(0xFF0F172A),
                      ),
                    ),
                    Text(
                      hint,
                      style: TextStyle(
                        fontSize: 10,
                        color: isDark ? Colors.white60 : Colors.black54,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              Icon(
                Icons.arrow_forward_ios_rounded,
                size: 11,
                color: color.withValues(alpha: 0.8),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildActionsRow(BuildContext context, bool isDark) {
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            _formatTime(message.createdAt),
            style: TextStyle(fontSize: 10, color: isDark ? Colors.white38 : Colors.black38),
          ),
          const SizedBox(width: 8),
          _ActionBtn(
            icon: Icons.reply_rounded,
            onTap: () => onReply(message),
            color: isDark ? Colors.white38 : Colors.black38,
          ),
          _ActionBtn(
            icon: Icons.copy_rounded,
            onTap: () => Clipboard.setData(ClipboardData(text: message.content)),
            color: isDark ? Colors.white38 : Colors.black38,
          ),
          if (!isUser)
            _ActionBtn(
              icon: isSpeaking ? Icons.stop_rounded : Icons.volume_up_rounded,
              onTap: () => onSpeak(message),
              color: isSpeaking ? AppColors.rosePink : (isDark ? Colors.white38 : Colors.black38),
            ),
          if (!isUser)
            PopupMenuButton<ExportFormat>(
              padding: EdgeInsets.zero,
              tooltip: 'Export Message',
              itemBuilder: (context) => [
                const PopupMenuItem(value: ExportFormat.pdf, child: Text('Export as PDF')),
                const PopupMenuItem(value: ExportFormat.docx, child: Text('Export as DOCX')),
                const PopupMenuItem(value: ExportFormat.pptx, child: Text('Export as PPT')),
              ],
              onSelected: onExport,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4),
                child: Icon(Icons.more_vert_rounded, size: 14, color: isDark ? Colors.white38 : Colors.black38),
              ),
            ),
        ],
      ),
    );
  }

      void _showMessageActions(BuildContext context) async {
    // Haptic feedback
    HapticFeedback.mediumImpact();

    final RenderBox renderBox =
        context.findRenderObject() as RenderBox;
    final size = MediaQuery.of(context);
    final offset = renderBox.localToGlobal(Offset.zero);

    final result = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        Rect.fromPoints(offset, offset),
        Offset.zero & size.size,
      ),
      items: [
        const PopupMenuItem(
          value: 'copy',
          child: Row(children: [
            Icon(Icons.copy_rounded, size: 18),
            SizedBox(width: 8),
            Text('Copy'),
          ]),
        ),
        const PopupMenuItem(
          value: 'reply',
          child: Row(children: [
            Icon(Icons.reply_rounded, size: 18),
            SizedBox(width: 8),
            Text('Reply'),
          ]),
        ),
        if (!isUser)
          PopupMenuItem(
            value: 'speak',
            child: Row(children: [
              Icon(
                isSpeaking ? Icons.stop_rounded : Icons.volume_up_rounded,
                size: 18,
              ),
              const SizedBox(width: 8),
              Text(isSpeaking ? 'Stop Speaking' : 'Read Aloud'),
            ]),
          ),
        if (!isUser) const PopupMenuDivider(),
        if (!isUser)
          const PopupMenuItem(
            value: 'export',
            child: Row(children: [
              Icon(Icons.ios_share_rounded, size: 18),
              SizedBox(width: 8),
              Text('Export as PDF'),
            ]),
          ),
      ],
    );

    switch (result) {
      case 'copy':
        Clipboard.setData(ClipboardData(text: message.content));
        if (context.mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text('Copied to clipboard'),
              behavior: SnackBarBehavior.floating,
            ),
          );
        }
        break;
      case 'reply':
        onReply(message);
        break;
      case 'speak':
        onSpeak(message);
        break;
      case 'export':
        onExport(ExportFormat.pdf);
        break;
    }
  }

  String _formatTime(DateTime dt) {
    final localDt = dt.toLocal();
    int hour = localDt.hour;
    final min = localDt.minute.toString().padLeft(2, '0');
    final ampm = hour >= 12 ? 'PM' : 'AM';
    hour = hour % 12;
    if (hour == 0) hour = 12;
    return '$hour:$min $ampm';
  }
}

class _ActionBtn extends StatelessWidget {
  final IconData icon;
  final VoidCallback onTap;
  final Color? color;

  const _ActionBtn({required this.icon, required this.onTap, this.color});

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4),
        child: Icon(icon, size: 14, color: color ?? Colors.white38),
      ),
    );
  }
}

class _ExportTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _ExportTile({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(14),
          color: color.withValues(alpha: 0.1),
          border: Border.all(color: color.withValues(alpha: 0.25)),
        ),
        child: Row(
          children: [
            Icon(icon, color: color, size: 24),
            const SizedBox(width: 12),
            Text(label, style: TextStyle(
              color: color, fontWeight: FontWeight.w600, fontSize: 15)),
          ],
        ),
      ),
    );
  }
}

class _AudioMessageWidget extends StatefulWidget {
  final MessageModel message;
  final bool isUser;
  final bool isDark;

  const _AudioMessageWidget({required this.message, required this.isUser, required this.isDark});

  @override
  State<_AudioMessageWidget> createState() => _AudioMessageWidgetState();
}

class _AudioMessageWidgetState extends State<_AudioMessageWidget> {
  final AudioPlayer _audioPlayer = AudioPlayer();
  bool _isPlaying = false;
  Duration _duration = Duration.zero;
  Duration _position = Duration.zero;

  @override
  void initState() {
    super.initState();
    _audioPlayer.onPlayerStateChanged.listen((state) {
      if (mounted) setState(() => _isPlaying = state == PlayerState.playing);
    });
    _audioPlayer.onDurationChanged.listen((d) {
      if (mounted) setState(() => _duration = d);
    });
    _audioPlayer.onPositionChanged.listen((p) {
      if (mounted) setState(() => _position = p);
    });
  }

  @override
  void dispose() {
    _audioPlayer.dispose();
    super.dispose();
  }

  void _togglePlay() async {
    if (_isPlaying) {
      await _audioPlayer.pause();
    } else {
      if (widget.message.audioUrl != null) {
        await _audioPlayer.play(UrlSource(widget.message.audioUrl!));
      } else {
        // Fallback or demo
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Audio file not found')));
      }
    }
  }

  String _formatDuration(Duration d) {
    final min = d.inMinutes;
    final sec = (d.inSeconds % 60).toString().padLeft(2, '0');
    return '$min:$sec';
  }

  @override
  Widget build(BuildContext context) {
    final textColor = widget.isUser ? Colors.white : (widget.isDark ? Colors.white : Colors.black87);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        IconButton(
          icon: Icon(_isPlaying ? Icons.pause_circle_filled_rounded : Icons.play_circle_fill_rounded, 
            color: textColor, size: 36),
          onPressed: _togglePlay,
          padding: EdgeInsets.zero,
          constraints: const BoxConstraints(),
        ),
        const SizedBox(width: 12),
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Voice Message', style: TextStyle(color: textColor, fontWeight: FontWeight.w600, fontSize: 14)),
            const SizedBox(height: 4),
            Text('${_formatDuration(_position)} / ${_formatDuration(_duration)}', 
              style: TextStyle(color: textColor.withValues(alpha: 0.7), fontSize: 12)),
          ],
        ),
      ],
    );
  }
}

class _ImageMessageWidget extends StatelessWidget {
  final MessageModel message;
  final bool isUser;
  final bool isDark;

  const _ImageMessageWidget({required this.message, required this.isUser, required this.isDark});

  bool get _isLocalFile {
    final path = message.fileUrl;
    if (path == null) return false;
    if (path.startsWith('http://') || path.startsWith('https://')) return false;
    try {
      return File(path).existsSync();
    } catch (_) {
      return false;
    }
  }

  void _showFullScreenImage(BuildContext context) {
    final path = message.fileUrl;
    if (path == null) return;
    final isLocal = _isLocalFile;
    final fullUrl = path.startsWith('http') ? path : '${ApiConstants.baseUrl}$path';

    showDialog(
      context: context,
      builder: (_) => Scaffold(
        backgroundColor: Colors.black,
        appBar: AppBar(
          backgroundColor: Colors.black,
          iconTheme: const IconThemeData(color: Colors.white),
          actions: [
            if (!isLocal)
              IconButton(
                icon: const Icon(Icons.download_rounded),
                onPressed: () async {
                  final uri = Uri.parse(fullUrl);
                  if (await canLaunchUrl(uri)) {
                    await launchUrl(uri, mode: LaunchMode.externalApplication);
                  }
                },
              ),
          ],
        ),
        body: Center(
          child: InteractiveViewer(
            child: isLocal ? Image.file(File(path)) : Image.network(fullUrl),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (message.fileUrl == null) {
      return Text('Image not found', style: TextStyle(color: isUser ? Colors.white : (isDark ? Colors.white : Colors.black87)));
    }
    
    final isLocal = _isLocalFile;
    final fullUrl = message.fileUrl!.startsWith('http') ? message.fileUrl! : '${ApiConstants.baseUrl}${message.fileUrl}';
    
    return GestureDetector(
      onTap: () => _showFullScreenImage(context),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: isLocal
            ? Image.file(
                File(message.fileUrl!),
                width: 200,
                height: 200,
                fit: BoxFit.cover,
                errorBuilder: (context, error, stackTrace) => const SizedBox(
                  width: 200, height: 200, child: Center(child: Icon(Icons.broken_image_rounded, size: 40)),
                ),
              )
            : Image.network(
                fullUrl,
                width: 200,
                height: 200,
                fit: BoxFit.cover,
                errorBuilder: (context, error, stackTrace) => const SizedBox(
                  width: 200, height: 200, child: Center(child: Icon(Icons.broken_image_rounded, size: 40)),
                ),
              ),
      ),
    );
  }
}

class _FileMessageWidget extends StatelessWidget {
  final MessageModel message;
  final bool isUser;
  final bool isDark;

  const _FileMessageWidget({required this.message, required this.isUser, required this.isDark});

  @override
  Widget build(BuildContext context) {
    final textColor = isUser ? Colors.white : (isDark ? Colors.white : Colors.black87);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: textColor.withValues(alpha: 0.1),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Icon(Icons.insert_drive_file_rounded, color: textColor, size: 28),
        ),
        const SizedBox(width: 12),
        Flexible(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(message.fileName ?? 'Document', 
                style: TextStyle(color: textColor, fontWeight: FontWeight.w600, fontSize: 14),
                maxLines: 1, overflow: TextOverflow.ellipsis),
              const SizedBox(height: 4),
              GestureDetector(
                onTap: () async {
                  if (message.fileUrl != null) {
                    try {
                      if (!message.fileUrl!.startsWith('http') && File(message.fileUrl!).existsSync()) {
                        await OpenFile.open(message.fileUrl!);
                        return;
                      }
                    } catch (_) {}
                    final fullUrl = message.fileUrl!.startsWith('http') 
                        ? message.fileUrl! 
                        : '${ApiConstants.baseUrl}${message.fileUrl}';
                    final uri = Uri.parse(fullUrl);
                    if (await canLaunchUrl(uri)) {
                      await launchUrl(uri, mode: LaunchMode.externalApplication);
                    }
                  }
                },
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                  decoration: BoxDecoration(
                    color: isUser ? Colors.white.withValues(alpha: 0.2) : AppColors.rosePurple.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: Text('View / Download', 
                    style: TextStyle(
                      color: isUser ? Colors.white : AppColors.rosePurple, 
                      fontSize: 12, 
                      fontWeight: FontWeight.w600
                    )
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
