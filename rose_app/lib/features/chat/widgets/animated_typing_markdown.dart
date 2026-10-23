import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';

class AnimatedTypingMarkdown extends StatefulWidget {
  final String text;
  final bool animate;
  final bool isStreaming;
  final MarkdownStyleSheet? styleSheet;
  final void Function(String text, String? href, String title)? onTapLink;
  final VoidCallback? onType;
  final VoidCallback? onTypingComplete;

  const AnimatedTypingMarkdown({
    super.key,
    required this.text,
    this.animate = true,
    this.isStreaming = false,
    this.styleSheet,
    this.onTapLink,
    this.onType,
    this.onTypingComplete,
  });

  @override
  State<AnimatedTypingMarkdown> createState() => _AnimatedTypingMarkdownState();
}

class _AnimatedTypingMarkdownState extends State<AnimatedTypingMarkdown> {
  int _displayedLength = 0;
  Timer? _timer;
  bool _cursorVisible = true;
  Timer? _cursorTimer;

  @override
  void initState() {
    super.initState();
    if (!widget.animate) {
      _displayedLength = widget.text.length;
    } else {
      _displayedLength = 0;
      _startTyping();
      _startCursorBlink();
    }
  }

  @override
  void didUpdateWidget(AnimatedTypingMarkdown oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!widget.animate) {
      _displayedLength = widget.text.length;
      _stopTyping();
      return;
    }

    if (widget.text.length > _displayedLength) {
      if (_timer == null || !_timer!.isActive) {
        _startTyping();
      }
    }
  }

  void _startCursorBlink() {
    _cursorTimer?.cancel();
    _cursorTimer = Timer.periodic(const Duration(milliseconds: 500), (_) {
      if (mounted) {
        setState(() {
          _cursorVisible = !_cursorVisible;
        });
      }
    });
  }

  void _startTyping() {
    _timer?.cancel();
    // Typing ticker: runs every 22ms (~45fps)
    _timer = Timer.periodic(const Duration(milliseconds: 22), (timer) {
      if (!mounted) {
        timer.cancel();
        return;
      }

      if (_displayedLength >= widget.text.length) {
        if (!widget.isStreaming) {
          timer.cancel();
          _cursorTimer?.cancel();
          widget.onTypingComplete?.call();
          if (mounted) setState(() {});
        }
        return;
      }

      final remaining = widget.text.length - _displayedLength;
      // Dynamic pacing: type faster for long blocks so it never drags
      final step = (remaining / 25).clamp(1, 8).toInt();
      final newLength = (_displayedLength + step).clamp(0, widget.text.length);

      setState(() {
        _displayedLength = newLength;
      });

      widget.onType?.call();

      if (_displayedLength >= widget.text.length && !widget.isStreaming) {
        timer.cancel();
        _cursorTimer?.cancel();
        widget.onTypingComplete?.call();
      }
    });
  }

  void _stopTyping() {
    _timer?.cancel();
    _cursorTimer?.cancel();
  }

  @override
  void dispose() {
    _stopTyping();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // If typing is completely done or animation was disabled
    final isDone = !widget.animate || (_displayedLength >= widget.text.length && !widget.isStreaming);
    
    if (isDone) {
      return MarkdownBody(
        data: widget.text,
        onTapLink: widget.onTapLink,
        styleSheet: widget.styleSheet,
      );
    }

    final currentSub = widget.text.substring(0, _displayedLength);
    final cursor = _cursorVisible ? ' ▋' : '  ';

    return MarkdownBody(
      data: '$currentSub$cursor',
      onTapLink: widget.onTapLink,
      styleSheet: widget.styleSheet,
    );
  }
}
