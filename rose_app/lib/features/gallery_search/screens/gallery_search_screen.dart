import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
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
  bool _isAutoScanning = false;

  @override
  void initState() {
    super.initState();
    _autoScanAndLoadGallery();
  }

  // Automatically scan device storage gallery folders silently
  Future<void> _autoScanAndLoadGallery() async {
    setState(() => _isAutoScanning = true);

    // Initial load from local DB
    final initialResults =
        await GalleryDatabase.searchPhotos(_searchController.text);
    if (mounted) {
      setState(() => _searchResults = initialResults);
    }

    // Auto-discover photos from device gallery folders
    try {
      final galleryPhotos = await _scanDeviceStorageFolders();
      for (final photoPath in galleryPhotos) {
        await _indexer.processAndIndexImage(photoPath);
      }
    } catch (_) {}

    final updatedResults =
        await GalleryDatabase.searchPhotos(_searchController.text);
    if (mounted) {
      setState(() {
        _isAutoScanning = false;
        _searchResults = updatedResults;
      });
    }
  }

  // Helper to discover gallery image files from standard device paths
  Future<List<String>> _scanDeviceStorageFolders() async {
    final photoPaths = <String>[];
    final targetDirs = [
      '/storage/emulated/0/DCIM/Camera',
      '/storage/emulated/0/DCIM',
      '/storage/emulated/0/Pictures',
      '/storage/emulated/0/Download',
    ];

    for (final dirPath in targetDirs) {
      final dir = Directory(dirPath);
      if (await dir.exists()) {
        try {
          final entities = dir.listSync(recursive: true, followLinks: false);
          for (final entity in entities) {
            if (entity is File) {
              final p = entity.path.toLowerCase();
              if (p.endsWith('.jpg') ||
                  p.endsWith('.jpeg') ||
                  p.endsWith('.png') ||
                  p.endsWith('.webp')) {
                photoPaths.add(entity.path);
              }
            }
          }
        } catch (_) {}
      }
    }
    return photoPaths;
  }

  // Search local database
  Future<void> _performSearch(String query) async {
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
                icon: const Icon(Icons.close_rounded,
                    color: Colors.white, size: 28),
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
    final isQueryEmpty = _searchController.text.trim().isEmpty;

    return ModuleScaffold(
      title: 'Gallery Search',
      icon: Icons.image_search_rounded,
      accentColor: const Color(0xFFE056FD),
      actions: null, // No extra buttons in top bar
      children: [
        // Single Clean Search Input
        GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
          child: TextField(
            controller: _searchController,
            style: const TextStyle(color: Colors.white),
            decoration: InputDecoration(
              hintText: 'Search in your gallery (e.g. "dog", "Aadhaar")',
              hintStyle: TextStyle(color: Colors.white.withValues(alpha: 0.5)),
              prefixIcon:
                  const Icon(Icons.search_rounded, color: Color(0xFFE056FD)),
              suffixIcon: _searchController.text.isNotEmpty
                  ? IconButton(
                      icon: const Icon(Icons.clear_rounded,
                          color: Colors.white54),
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

        if (_isAutoScanning) ...[
          const SizedBox(height: 8),
          const LinearProgressIndicator(
            color: Color(0xFFE056FD),
            backgroundColor: Colors.white12,
          ),
        ],

        const SizedBox(height: 16),

        // Results Grid View
        SizedBox(
          height: screenHeight * 0.72,
          child: _searchResults.isEmpty
              ? Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        isQueryEmpty
                            ? Icons.photo_library_outlined
                            : Icons.image_not_supported_rounded,
                        size: 56,
                        color: Colors.white.withValues(alpha: 0.3),
                      ),
                      const SizedBox(height: 16),
                      Text(
                        isQueryEmpty
                            ? 'Search your gallery'
                            : 'No matching photos found.',
                        style: TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                          color: Colors.white.withValues(alpha: 0.8),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 24.0),
                        child: Text(
                          isQueryEmpty
                              ? 'Type a keyword above to search objects or document text'
                              : 'Try searching for "dog", "car", "Aadhaar", or "invoice"',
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
              : GridView.builder(
                  padding: const EdgeInsets.all(2),
                  gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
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
