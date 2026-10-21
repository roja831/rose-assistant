import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../services/gallery_db.dart';
import '../services/photo_indexer.dart';

class GallerySearchScreen extends ConsumerStatefulWidget {
  const GallerySearchScreen({super.key});

  @override
  ConsumerState<GallerySearchScreen> createState() =>
      _GallerySearchScreenState();
}

class _GallerySearchScreenState extends ConsumerState<GallerySearchScreen> {
  final PhotoIndexer _indexer = PhotoIndexer();
  final TextEditingController _searchController = TextEditingController();
  List<String> _searchResults = [];
  bool _isIndexing = false;
  int _indexedCount = 0;

  @override
  void initState() {
    super.initState();
    _loadInitialData();
  }

  Future<void> _loadInitialData() async {
    final count = await GalleryDatabase.getPhotoCount();
    if (mounted) {
      setState(() => _indexedCount = count);
    }
  }

  // Add photos to local index
  Future<void> _pickAndIndexPhotos() async {
    final ImagePicker picker = ImagePicker();
    final List<XFile> images = await picker.pickMultiImage();

    if (images.isNotEmpty) {
      setState(() => _isIndexing = true);
      for (var image in images) {
        await _indexer.processAndIndexImage(image.path);
      }
      final count = await GalleryDatabase.getPhotoCount();
      if (mounted) {
        setState(() {
          _isIndexing = false;
          _indexedCount = count;
        });
        if (_searchController.text.trim().isNotEmpty) {
          _performSearch(_searchController.text);
        }
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('${images.length} photo(s) indexed on-device with AI!'),
            backgroundColor: const Color(0xFFE056FD),
          ),
        );
      }
    }
  }

  // Search local database
  Future<void> _performSearch(String query) async {
    if (query.trim().isEmpty) {
      setState(() => _searchResults = []);
      return;
    }
    final results = await GalleryDatabase.searchPhotos(query);
    setState(() => _searchResults = results);
  }

  void _showImagePreview(String path) {
    showDialog(
      context: context,
      builder: (context) => Dialog(
        backgroundColor: Colors.transparent,
        child: ClipRRect(
          borderRadius: BorderRadius.circular(16),
          child: Stack(
            alignment: Alignment.topRight,
            children: [
              Image.file(File(path), fit: BoxFit.contain),
              IconButton(
                icon: const Icon(Icons.close_rounded, color: Colors.white, size: 28),
                onPressed: () => Navigator.pop(context),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    _indexer.dispose();
    _searchController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final screenHeight = MediaQuery.of(context).size.height;

    return ModuleScaffold(
      title: 'Gallery Search',
      icon: Icons.image_search_rounded,
      accentColor: const Color(0xFFE056FD),
      actions: [
        IconButton(
          icon: const Icon(Icons.add_photo_alternate_rounded, color: Colors.white),
          tooltip: 'Index Photos',
          onPressed: _pickAndIndexPhotos,
        ),
      ],
      children: [
        // Search Input Card
        GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
          child: TextField(
            controller: _searchController,
            style: const TextStyle(color: Colors.white),
            decoration: InputDecoration(
              hintText: 'Search in your gallery (e.g. "dog", "Aadhaar")',
              hintStyle: TextStyle(color: Colors.white.withValues(alpha: 0.5)),
              prefixIcon: const Icon(Icons.search_rounded, color: Color(0xFFE056FD)),
              suffixIcon: _searchController.text.isNotEmpty
                  ? IconButton(
                      icon: const Icon(Icons.clear_rounded, color: Colors.white54),
                      onPressed: () {
                        _searchController.clear();
                        _performSearch('');
                      },
                    )
                  : null,
              border: InputBorder.none,
            ),
            onChanged: _performSearch,
          ),
        ),

        if (_isIndexing) ...[
          const SizedBox(height: 12),
          const LinearProgressIndicator(
            color: Color(0xFFE056FD),
            backgroundColor: Colors.white12,
          ),
          const SizedBox(height: 6),
          const Center(
            child: Text(
              'Running On-Device ML Kit (Objects + OCR)...',
              style: TextStyle(color: Colors.white70, fontSize: 12),
            ),
          ),
        ],

        const SizedBox(height: 12),

        // Action Button & Status Bar
        Row(
          children: [
            Expanded(
              child: Text(
                _indexedCount == 0
                    ? 'No photos indexed yet.'
                    : '$_indexedCount photo(s) indexed on-device',
                style: TextStyle(
                  color: Colors.white.withValues(alpha: 0.7),
                  fontSize: 13,
                ),
              ),
            ),
            ElevatedButton.icon(
              onPressed: _pickAndIndexPhotos,
              style: ElevatedButton.styleFrom(
                backgroundColor: const Color(0xFFE056FD),
                foregroundColor: Colors.white,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
              ),
              icon: const Icon(Icons.photo_library_rounded, size: 18),
              label: const Text('Index Photos'),
            ),
          ],
        ),

        const SizedBox(height: 16),

        // Results Container / Grid
        SizedBox(
          height: screenHeight * 0.65,
          child: _searchController.text.trim().isEmpty
              ? Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        Icons.search_rounded,
                        size: 64,
                        color: Colors.white.withValues(alpha: 0.3),
                      ),
                      const SizedBox(height: 16),
                      Text(
                        'Search in your gallery',
                        style: TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                          color: Colors.white.withValues(alpha: 0.8),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 24.0),
                        child: Text(
                          'Search for objects like "dog", "car" or document text like "Aadhaar", "Invoice"',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.5),
                            fontSize: 13,
                          ),
                        ),
                      ),
                    ],
                  ),
                )
              : _searchResults.isEmpty
                  ? Center(
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(
                            Icons.image_not_supported_rounded,
                            size: 48,
                            color: Colors.white.withValues(alpha: 0.3),
                          ),
                          const SizedBox(height: 12),
                          Text(
                            'No matching photos found.',
                            style: TextStyle(
                              color: Colors.white.withValues(alpha: 0.7),
                              fontSize: 15,
                            ),
                          ),
                        ],
                      ),
                    )
                  : GridView.builder(
                      padding: const EdgeInsets.all(4),
                      gridDelegate:
                          const SliverGridDelegateWithFixedCrossAxisCount(
                        crossAxisCount: 3,
                        crossAxisSpacing: 8,
                        mainAxisSpacing: 8,
                      ),
                      itemCount: _searchResults.length,
                      itemBuilder: (context, index) {
                        final file = File(_searchResults[index]);
                        return GestureDetector(
                          onTap: () => _showImagePreview(_searchResults[index]),
                          child: ClipRRect(
                            borderRadius: BorderRadius.circular(12),
                            child: Image.file(
                              file,
                              fit: BoxFit.cover,
                              errorBuilder: (_, __, ___) => Container(
                                color: Colors.white10,
                                child: const Icon(
                                  Icons.broken_image_rounded,
                                  color: Colors.white30,
                                ),
                              ),
                            ),
                          ),
                        );
                      },
                    ),
        ),
      ],
    );
  }
}
