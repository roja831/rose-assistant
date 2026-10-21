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
    final results = await GalleryDatabase.searchPhotos('');
    if (mounted) {
      setState(() {
        _indexedCount = count;
        _searchResults = results;
      });
    }
  }

  // Add photos to local index from gallery
  Future<void> _pickAndIndexPhotos() async {
    final ImagePicker picker = ImagePicker();
    final List<XFile> images = await picker.pickMultiImage();

    if (images.isNotEmpty) {
      setState(() => _isIndexing = true);
      for (var image in images) {
        await _indexer.processAndIndexImage(image.path);
      }
      final count = await GalleryDatabase.getPhotoCount();
      final results = await GalleryDatabase.searchPhotos(_searchController.text);
      if (mounted) {
        setState(() {
          _isIndexing = false;
          _indexedCount = count;
          _searchResults = results;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('${images.length} photo(s) indexed with On-Device AI!'),
            backgroundColor: const Color(0xFFE056FD),
          ),
        );
      }
    }
  }

  // Take photo with camera and index immediately
  Future<void> _takeAndIndexPhoto() async {
    final ImagePicker picker = ImagePicker();
    final XFile? image = await picker.pickImage(source: ImageSource.camera);

    if (image != null) {
      setState(() => _isIndexing = true);
      await _indexer.processAndIndexImage(image.path);
      final count = await GalleryDatabase.getPhotoCount();
      final results = await GalleryDatabase.searchPhotos(_searchController.text);
      if (mounted) {
        setState(() {
          _isIndexing = false;
          _indexedCount = count;
          _searchResults = results;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Camera photo indexed with On-Device AI!'),
            backgroundColor: Color(0xFFE056FD),
          ),
        );
      }
    }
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
    final isQueryEmpty = _searchController.text.trim().isEmpty;

    return ModuleScaffold(
      title: 'Gallery Search',
      icon: Icons.image_search_rounded,
      accentColor: const Color(0xFFE056FD),
      actions: [
        IconButton(
          icon: const Icon(Icons.camera_alt_rounded, color: Colors.white),
          tooltip: 'Take Photo',
          onPressed: _takeAndIndexPhoto,
        ),
        IconButton(
          icon: const Icon(Icons.add_photo_alternate_rounded, color: Colors.white),
          tooltip: 'Select Gallery Photos',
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

        // Action Buttons & Status Bar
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
              label: const Text('Add Photos'),
            ),
          ],
        ),

        const SizedBox(height: 16),

        // Search Suggestion Chips
        if (isQueryEmpty && _indexedCount > 0) ...[
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                _SuggestionChip(
                  label: 'Aadhaar',
                  icon: Icons.badge_rounded,
                  onTap: () {
                    _searchController.text = 'Aadhaar';
                    _performSearch('Aadhaar');
                  },
                ),
                _SuggestionChip(
                  label: 'Dog / Pet',
                  icon: Icons.pets_rounded,
                  onTap: () {
                    _searchController.text = 'dog';
                    _performSearch('dog');
                  },
                ),
                _SuggestionChip(
                  label: 'Invoice / Bill',
                  icon: Icons.receipt_long_rounded,
                  onTap: () {
                    _searchController.text = 'invoice';
                    _performSearch('invoice');
                  },
                ),
                _SuggestionChip(
                  label: 'Car',
                  icon: Icons.directions_car_rounded,
                  onTap: () {
                    _searchController.text = 'car';
                    _performSearch('car');
                  },
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),
        ],

        // Results Container / Grid
        SizedBox(
          height: screenHeight * 0.60,
          child: _searchResults.isEmpty
              ? Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        isQueryEmpty ? Icons.photo_library_outlined : Icons.image_not_supported_rounded,
                        size: 56,
                        color: Colors.white.withValues(alpha: 0.3),
                      ),
                      const SizedBox(height: 16),
                      Text(
                        isQueryEmpty ? 'No photos indexed yet' : 'No matching photos found.',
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
                              ? 'Tap "Add Photos" to pick images from your gallery for AI indexing.'
                              : 'Try searching for "dog", "car", "Aadhaar", or "bill"',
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
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8.0),
                      child: Text(
                        isQueryEmpty
                            ? 'All Indexed Photos (${_searchResults.length})'
                            : 'Matching Results (${_searchResults.length})',
                        style: const TextStyle(
                          color: Colors.white70,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    Expanded(
                      child: GridView.builder(
                        padding: const EdgeInsets.all(2),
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
                ),
        ),
      ],
    );
  }
}

class _SuggestionChip extends StatelessWidget {
  final String label;
  final IconData icon;
  final VoidCallback onTap;

  const _SuggestionChip({
    required this.label,
    required this.icon,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(right: 8),
      child: ActionChip(
        avatar: Icon(icon, size: 16, color: const Color(0xFFE056FD)),
        label: Text(
          label,
          style: const TextStyle(color: Colors.white, fontSize: 12),
        ),
        backgroundColor: Colors.white.withValues(alpha: 0.1),
        side: BorderSide(color: Colors.white.withValues(alpha: 0.2)),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        onPressed: onTap,
      ),
    );
  }
}
