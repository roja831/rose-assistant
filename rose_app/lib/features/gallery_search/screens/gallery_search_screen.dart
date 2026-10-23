import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:photo_manager/photo_manager.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:share_plus/share_plus.dart';
import 'package:path_provider/path_provider.dart';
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

class _GallerySearchScreenState extends ConsumerState<GallerySearchScreen>
    with WidgetsBindingObserver {
  final PhotoIndexer _indexer = PhotoIndexer();
  final TextEditingController _searchController = TextEditingController();

  List<String> _searchResults = [];

  // Folder / Album selection state
  List<AssetPathEntity> _albums = [];
  AssetPathEntity? _selectedAlbum;

  String get _selectedAlbumName => _selectedAlbum?.name ?? 'All Photos';

  // Multi-selection state for Share / Download
  final Set<String> _selectedPaths = {};
  bool get _isSelectionMode => _selectedPaths.isNotEmpty;
  bool _isDownloading = false;

  // Indexing state
  bool _isScanning = false;
  int _scanTotal = 0;
  int _scanDone = 0;
  int _indexedCount = 0;
  bool _permissionDenied = false;
  bool _firstLoadDone = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _initGallery();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      // Re-check permissions and resume indexing if user returned from Settings
      _requestPermissionAndScan();
    }
  }

  Future<void> _initGallery() async {
    // Load already-indexed count and results from DB first (instant)
    final existing = await GalleryDatabase.searchPhotos('');
    final count = await GalleryDatabase.getPhotoCount();
    if (mounted) {
      setState(() {
        _searchResults = existing;
        _indexedCount = count;
        _firstLoadDone = true;
      });
    }

    // Request permissions and start incremental scan
    await _requestPermissionAndScan();
  }

  Future<void> _requestPermissionAndScan() async {
    final ps = await PhotoManager.requestPermissionExtend();
    bool hasAccess = ps.isAuth || ps.hasAccess;

    if (!hasAccess) {
      final phStatus = await Permission.photos.status;
      if (phStatus.isGranted || phStatus.isLimited) {
        hasAccess = true;
      }
    }

    if (!hasAccess) {
      if (mounted) setState(() => _permissionDenied = true);
      return;
    }

    if (mounted) {
      setState(() => _permissionDenied = false);
    }

    // Refresh album list
    try {
      final albums = await PhotoManager.getAssetPathList(
        type: RequestType.image,
        hasAll: true,
      );
      if (mounted) {
        setState(() => _albums = albums);
      }
    } catch (_) {}

    await _scanGallery();
  }

  Future<void> _scanGallery() async {
    if (_isScanning) return;

    try {
      if (mounted) {
        setState(() {
          _isScanning = true;
          _scanTotal = 0;
          _scanDone = 0;
        });
      }

      // Fetch already-indexed photo paths from SQLite to skip redundant processing
      final indexedPaths = await GalleryDatabase.getAllIndexedPaths();

      // Retrieve primary album(s) to scan
      List<AssetPathEntity> albums;
      if (_selectedAlbum != null) {
        albums = [_selectedAlbum!];
      } else {
        albums = await PhotoManager.getAssetPathList(
          type: RequestType.image,
          onlyAll: true,
        );
        if (albums.isEmpty) {
          albums = await PhotoManager.getAssetPathList(type: RequestType.image);
        }
      }

      int totalAssets = 0;
      for (final album in albums) {
        totalAssets += await album.assetCountAsync;
      }

      if (!mounted) return;
      setState(() {
        _scanTotal = totalAssets;
      });

      int processedCount = 0;
      for (final album in albums) {
        final albumCount = await album.assetCountAsync;
        const pageSize = 50;
        int page = 0;

        while (page * pageSize < albumCount) {
          final assets = await album.getAssetListPaged(
            page: page,
            size: pageSize,
          );

          for (final asset in assets) {
            if (!mounted) return;
            processedCount++;

            // Prefer .file for cached access, fallback to .originFile
            final file = await asset.file ?? await asset.originFile;
            if (file != null) {
              if (!indexedPaths.contains(file.path)) {
                await _indexer.processAndIndexImage(file.path);
                indexedPaths.add(file.path);
              }
            }

            if (mounted) {
              setState(() => _scanDone = processedCount);
            }

            // Periodically refresh UI so user sees live results
            if (processedCount % 10 == 0) {
              final count = await GalleryDatabase.getPhotoCount();
              final results =
                  await GalleryDatabase.searchPhotos(_searchController.text);
              if (mounted) {
                setState(() {
                  _indexedCount = count;
                  _searchResults = results;
                });
              }
            }
          }
          page++;
        }
      }

      // Final refresh after all assets processed
      final finalCount = await GalleryDatabase.getPhotoCount();
      final finalResults =
          await GalleryDatabase.searchPhotos(_searchController.text);
      if (mounted) {
        setState(() {
          _indexedCount = finalCount;
          _searchResults = finalResults;
        });
      }
    } catch (e) {
      debugPrint('Error during gallery scan: $e');
    } finally {
      if (mounted) {
        setState(() => _isScanning = false);
      }
    }
  }

  Future<void> _performSearch(String query) async {
    final results = await GalleryDatabase.searchPhotos(query);
    if (mounted) setState(() => _searchResults = results);
  }

  void _toggleSelectAll() {
    setState(() {
      if (_selectedPaths.length == _searchResults.length) {
        _selectedPaths.clear();
      } else {
        _selectedPaths.addAll(_searchResults);
      }
    });
  }

  Future<void> _shareSelectedImages() async {
    if (_selectedPaths.isEmpty) return;
    try {
      final tempDir = await getTemporaryDirectory();
      final shareDir = Directory('${tempDir.path}/rose_share');
      if (!await shareDir.exists()) {
        await shareDir.create(recursive: true);
      }

      final xFiles = <XFile>[];
      for (final path in _selectedPaths) {
        final originalFile = File(path);
        if (await originalFile.exists()) {
          final fileName = path.split(RegExp(r'[\\/]')).last;
          final tempFile = File('${shareDir.path}/$fileName');
          await originalFile.copy(tempFile.path);
          xFiles.add(XFile(tempFile.path));
        } else {
          // If already in memory or valid path
          xFiles.add(XFile(path));
        }
      }

      if (xFiles.isEmpty) {
        throw Exception('No selected files could be accessed');
      }

      await SharePlus.instance.share(
        ShareParams(
          files: xFiles,
          text: 'Shared from ROSE Gallery',
        ),
      );
    } catch (e) {
      if (!mounted) return;
      String message = 'Failed to share: $e';
      if (e is MissingPluginException ||
          e.toString().contains('MissingPluginException')) {
        message =
            'Please restart the app completely (stop and re-run "flutter run"). New native plugins like share_plus cannot be loaded via hot reload.';
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(message),
          backgroundColor: Colors.redAccent,
          duration: const Duration(seconds: 6),
        ),
      );
    }
  }

  Future<void> _downloadSelectedImages() async {
    if (_selectedPaths.isEmpty || _isDownloading) return;

    setState(() => _isDownloading = true);
    int savedCount = 0;

    try {
      for (final path in _selectedPaths) {
        final file = File(path);
        if (await file.exists()) {
          final fileName = path.split(RegExp(r'[\\/]')).last;
          final newTitle =
              'ROSE_${DateTime.now().millisecondsSinceEpoch}_$fileName';

          try {
            await PhotoManager.editor.saveImageWithPath(
              path,
              title: newTitle,
            );
            savedCount++;
            continue;
          } catch (_) {}

          // Fallback: copy to public /storage/emulated/0/Pictures or /Download
          try {
            final picturesDir =
                Directory('/storage/emulated/0/Pictures/ROSE');
            if (!await picturesDir.exists()) {
              await picturesDir.create(recursive: true);
            }
            await file.copy('${picturesDir.path}/$newTitle');
            savedCount++;
          } catch (_) {
            try {
              final dlDir = Directory('/storage/emulated/0/Download');
              if (await dlDir.exists()) {
                await file.copy('${dlDir.path}/$newTitle');
                savedCount++;
              }
            } catch (_) {}
          }
        }
      }

      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          behavior: SnackBarBehavior.floating,
          backgroundColor: const Color(0xFF1E1E30),
          shape:
              RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          content: Row(
            children: [
              const Icon(Icons.check_circle_rounded,
                  color: Color(0xFFE056FD), size: 20),
              const SizedBox(width: 10),
              Text(
                '$savedCount photo${savedCount == 1 ? '' : 's'} saved to Gallery',
                style: const TextStyle(
                    color: Colors.white, fontWeight: FontWeight.w600),
              ),
            ],
          ),
        ),
      );

      setState(() {
        _selectedPaths.clear();
      });
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Download error: $e'),
          backgroundColor: Colors.redAccent,
        ),
      );
    } finally {
      if (mounted) setState(() => _isDownloading = false);
    }
  }

  void _selectAlbum(AssetPathEntity album) {
    setState(() {
      _selectedAlbum = album.isAll ? null : album;
    });
    _scanGallery();
  }

  void _showFolderPicker() async {
    // Refresh album list and counts
    try {
      final albums = await PhotoManager.getAssetPathList(
        type: RequestType.image,
        hasAll: true,
      );
      if (mounted) {
        setState(() => _albums = albums);
      }
    } catch (_) {}

    if (!mounted) return;

    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      isScrollControlled: true,
      builder: (context) {
        return Container(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.of(context).size.height * 0.7,
          ),
          decoration: BoxDecoration(
            color: const Color(0xFF161626).withValues(alpha: 0.96),
            borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
            border: Border.all(color: Colors.white12),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const SizedBox(height: 12),
              Container(
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: Colors.white24,
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
              const Padding(
                padding: EdgeInsets.all(16),
                child: Row(
                  children: [
                    Icon(Icons.folder_copy_rounded, color: Color(0xFFE056FD)),
                    SizedBox(width: 10),
                    Text(
                      'Select Folder to Index',
                      style: TextStyle(
                        color: Colors.white,
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ],
                ),
              ),
              const Divider(color: Colors.white12, height: 1),
              Expanded(
                child: _albums.isEmpty
                    ? const Center(
                        child: Text(
                          'No folders found',
                          style: TextStyle(color: Colors.white54),
                        ),
                      )
                    : ListView.builder(
                        itemCount: _albums.length,
                        itemBuilder: (context, index) {
                          final album = _albums[index];
                          final isSelected =
                              (_selectedAlbum == null && album.isAll) ||
                                  (_selectedAlbum?.id == album.id);
                          return FutureBuilder<int>(
                            future: album.assetCountAsync,
                            builder: (context, snapshot) {
                              final count = snapshot.data ?? 0;
                              return ListTile(
                                leading: Container(
                                  padding: const EdgeInsets.all(8),
                                  decoration: BoxDecoration(
                                    color: isSelected
                                        ? const Color(0xFFE056FD)
                                            .withValues(alpha: 0.2)
                                        : Colors.white10,
                                    borderRadius: BorderRadius.circular(10),
                                  ),
                                  child: Icon(
                                    album.isAll
                                        ? Icons.photo_library_rounded
                                        : Icons.folder_rounded,
                                    color: isSelected
                                        ? const Color(0xFFE056FD)
                                        : Colors.white70,
                                    size: 20,
                                  ),
                                ),
                                title: Text(
                                  album.isAll
                                      ? 'All Photos (Recents)'
                                      : album.name,
                                  style: TextStyle(
                                    color: Colors.white,
                                    fontWeight: isSelected
                                        ? FontWeight.bold
                                        : FontWeight.normal,
                                  ),
                                ),
                                subtitle: Text(
                                  '$count photo${count == 1 ? '' : 's'}',
                                  style: TextStyle(
                                    color: Colors.white.withValues(alpha: 0.5),
                                    fontSize: 12,
                                  ),
                                ),
                                trailing: isSelected
                                    ? const Icon(Icons.check_circle_rounded,
                                        color: Color(0xFFE056FD))
                                    : null,
                                onTap: () {
                                  Navigator.pop(context);
                                  _selectAlbum(album);
                                },
                              );
                            },
                          );
                        },
                      ),
              ),
            ],
          ),
        );
      },
    );
  }

  void _showImagePreview(String path) {
    showDialog(
      context: context,
      builder: (context) => Dialog(
        backgroundColor: Colors.transparent,
        child: ClipRRect(
          borderRadius: BorderRadius.circular(20),
          child: Stack(
            alignment: Alignment.topRight,
            children: [
              Hero(
                tag: path,
                child: Image.file(
                  File(path),
                  fit: BoxFit.contain,
                  errorBuilder: (_, __, ___) => const SizedBox(
                    height: 200,
                    child: Center(
                      child: Icon(Icons.broken_image_rounded,
                          color: Colors.white38, size: 48),
                    ),
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.all(6),
                child: CircleAvatar(
                  backgroundColor: Colors.black54,
                  radius: 16,
                  child: IconButton(
                    padding: EdgeInsets.zero,
                    icon: const Icon(Icons.close_rounded,
                        color: Colors.white, size: 18),
                    onPressed: () => Navigator.pop(context),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _indexer.dispose();
    _searchController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final screenHeight = MediaQuery.of(context).size.height;
    final isQueryEmpty = _searchController.text.trim().isEmpty;

    return PopScope(
      canPop: !_isSelectionMode,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop && _isSelectionMode) {
          setState(() => _selectedPaths.clear());
        }
      },
      child: ModuleScaffold(
        title: _isSelectionMode
            ? '${_selectedPaths.length} selected'
            : 'Search Gallery',
        icon: _isSelectionMode
            ? Icons.check_circle_rounded
            : Icons.image_search_rounded,
        accentColor: const Color(0xFFE056FD),
        actions: _isSelectionMode
            ? [
                // Select all / deselect all
                IconButton(
                  icon: Icon(
                    _selectedPaths.length == _searchResults.length
                        ? Icons.deselect_rounded
                        : Icons.select_all_rounded,
                    color: Colors.white,
                  ),
                  tooltip: _selectedPaths.length == _searchResults.length
                      ? 'Deselect all'
                      : 'Select all',
                  onPressed: _toggleSelectAll,
                ),
                // Share button
                IconButton(
                  icon: const Icon(Icons.share_rounded, color: Colors.white),
                  tooltip: 'Share selected',
                  onPressed: _shareSelectedImages,
                ),
                // Download button
                IconButton(
                  icon: _isDownloading
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: Color(0xFFE056FD),
                          ),
                        )
                      : const Icon(Icons.download_rounded,
                          color: Color(0xFFE056FD)),
                  tooltip: 'Save to Gallery',
                  onPressed: _isDownloading ? null : _downloadSelectedImages,
                ),
                // Close selection
                IconButton(
                  icon:
                      const Icon(Icons.close_rounded, color: Colors.white70),
                  tooltip: 'Cancel',
                  onPressed: () => setState(() => _selectedPaths.clear()),
                ),
              ]
            : [
                // Folder selection button
                IconButton(
                  icon: const Icon(Icons.folder_open_rounded,
                      color: Colors.white),
                  tooltip: 'Select folder to index',
                  onPressed: _permissionDenied ? null : _showFolderPicker,
                ),
                // Re-scan button
                if (!_isScanning)
                  IconButton(
                    icon: const Icon(Icons.refresh_rounded,
                        color: Colors.white),
                    tooltip: 'Re-index folder',
                    onPressed: _scanGallery,
                  ),
              ],
      children: [
        // ── Search bar ──────────────────────────────────────────
        GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
          child: TextField(
            controller: _searchController,
            style: const TextStyle(color: Colors.white),
            decoration: InputDecoration(
              hintText: 'Search gallery (e.g. "dog", "Aadhaar", "food")',
              hintStyle:
                  TextStyle(color: Colors.white.withValues(alpha: 0.5)),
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

        // ── Selected folder chip ─────────────────────────────────
        const SizedBox(height: 8),
        Row(
          children: [
            InkWell(
              onTap: _permissionDenied ? null : _showFolderPicker,
              borderRadius: BorderRadius.circular(20),
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                decoration: BoxDecoration(
                  color: _selectedAlbum != null
                      ? const Color(0xFFE056FD).withValues(alpha: 0.2)
                      : Colors.white.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                    color: _selectedAlbum != null
                        ? const Color(0xFFE056FD).withValues(alpha: 0.5)
                        : Colors.white12,
                  ),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(
                      _selectedAlbum != null
                          ? Icons.folder_rounded
                          : Icons.photo_library_rounded,
                      size: 14,
                      color: const Color(0xFFE056FD),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      _selectedAlbumName,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(width: 4),
                    const Icon(Icons.arrow_drop_down_rounded,
                        size: 18, color: Colors.white70),
                  ],
                ),
              ),
            ),
            if (_selectedAlbum != null) ...[
              const SizedBox(width: 8),
              InkWell(
                onTap: () {
                  setState(() => _selectedAlbum = null);
                  _scanGallery();
                },
                borderRadius: BorderRadius.circular(16),
                child: Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: const Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.close_rounded,
                          size: 13, color: Colors.white60),
                      SizedBox(width: 4),
                      Text('All Photos',
                          style: TextStyle(
                              color: Colors.white60, fontSize: 11)),
                    ],
                  ),
                ),
              ),
            ],
          ],
        ),

        // ── Permission denied banner ─────────────────────────────
        if (_permissionDenied) ...[
          const SizedBox(height: 12),
          GlassCard(
            padding: const EdgeInsets.all(14),
            child: Row(
              children: [
                const Icon(Icons.lock_outline_rounded,
                    color: Colors.orangeAccent),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Gallery Access Required',
                        style: TextStyle(
                            color: Colors.white,
                            fontWeight: FontWeight.bold,
                            fontSize: 13),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        'Grant photo access in Settings to search your gallery.',
                        style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.6),
                            fontSize: 12),
                      ),
                    ],
                  ),
                ),
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextButton(
                      onPressed: () async {
                        await _requestPermissionAndScan();
                      },
                      child: const Text('Allow',
                          style: TextStyle(
                              color: Color(0xFFE056FD),
                              fontWeight: FontWeight.bold)),
                    ),
                    TextButton(
                      onPressed: () async {
                        try {
                          await PhotoManager.openSetting();
                        } catch (_) {
                          await openAppSettings();
                        }
                      },
                      child: const Text('Settings',
                          style: TextStyle(color: Colors.white70)),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],

        // ── Indexing progress bar ────────────────────────────────
        if (_isScanning) ...[
          const SizedBox(height: 10),
          GlassCard(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    const SizedBox(
                      width: 14,
                      height: 14,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Color(0xFFE056FD),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Text(
                      _scanTotal > 0
                          ? 'Indexing $_selectedAlbumName: photo $_scanDone of $_scanTotal…'
                          : 'Preparing gallery scan…',
                      style: TextStyle(
                        color: Colors.white.withValues(alpha: 0.8),
                        fontSize: 12,
                      ),
                    ),
                  ],
                ),
                if (_scanTotal > 0) ...[
                  const SizedBox(height: 8),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(4),
                    child: LinearProgressIndicator(
                      value: _scanDone / _scanTotal,
                      color: const Color(0xFFE056FD),
                      backgroundColor: Colors.white12,
                      minHeight: 4,
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],

        // ── Stats pill ──────────────────────────────────────────
        if (_firstLoadDone && _indexedCount > 0 && !_isScanning) ...[
          const SizedBox(height: 10),
          Row(
            children: [
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 5),
                decoration: BoxDecoration(
                  color: const Color(0xFFE056FD).withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                      color: const Color(0xFFE056FD).withValues(alpha: 0.3)),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.photo_library_rounded,
                        color: Color(0xFFE056FD), size: 14),
                    const SizedBox(width: 6),
                    Text(
                      '$_indexedCount photos indexed ($_selectedAlbumName)',
                      style: const TextStyle(
                        color: Color(0xFFE056FD),
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
              if (!isQueryEmpty && _searchResults.isNotEmpty) ...[
                const SizedBox(width: 8),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 5),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: Text(
                    '${_searchResults.length} match${_searchResults.length == 1 ? '' : 'es'}',
                    style: TextStyle(
                      color: Colors.white.withValues(alpha: 0.7),
                      fontSize: 12,
                    ),
                  ),
                ),
              ],
            ],
          ),
        ],

        const SizedBox(height: 14),

        // ── Results grid ─────────────────────────────────────────
        SizedBox(
          height: screenHeight * 0.65,
          child: _searchResults.isEmpty
              ? Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        _permissionDenied
                            ? Icons.no_photography_rounded
                            : isQueryEmpty
                                ? Icons.photo_library_outlined
                                : Icons.image_not_supported_rounded,
                        size: 56,
                        color: Colors.white.withValues(alpha: 0.25),
                      ),
                      const SizedBox(height: 16),
                      Text(
                        _permissionDenied
                            ? 'Gallery access denied'
                            : isQueryEmpty
                                ? _isScanning
                                    ? 'Indexing your gallery…'
                                    : 'Type a keyword to search'
                                : 'No matching photos',
                        style: TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                          color: Colors.white.withValues(alpha: 0.7),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 32),
                        child: Text(
                          isQueryEmpty
                              ? 'Try "dog", "food", "Aadhaar", "invoice", "car"'
                              : 'Try a different keyword or re-index your gallery',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.4),
                            fontSize: 13,
                          ),
                        ),
                      ),
                    ],
                  ),
                )
              : GridView.builder(
                  padding: const EdgeInsets.all(2),
                  gridDelegate:
                      const SliverGridDelegateWithFixedCrossAxisCount(
                    crossAxisCount: 3,
                    crossAxisSpacing: 6,
                    mainAxisSpacing: 6,
                  ),
                  itemCount: _searchResults.length,
                  itemBuilder: (context, index) {
                    final path = _searchResults[index];
                    final isSelected = _selectedPaths.contains(path);

                    return GestureDetector(
                      onLongPress: () {
                        HapticFeedback.mediumImpact();
                        setState(() {
                          if (isSelected) {
                            _selectedPaths.remove(path);
                          } else {
                            _selectedPaths.add(path);
                          }
                        });
                      },
                      onTap: () {
                        if (_isSelectionMode) {
                          setState(() {
                            if (isSelected) {
                              _selectedPaths.remove(path);
                            } else {
                              _selectedPaths.add(path);
                            }
                          });
                        } else {
                          _showImagePreview(path);
                        }
                      },
                      child: AnimatedContainer(
                        duration: const Duration(milliseconds: 150),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(10),
                          border: isSelected
                              ? Border.all(
                                  color: const Color(0xFFE056FD),
                                  width: 2.5,
                                )
                              : null,
                        ),
                        child: ClipRRect(
                          borderRadius:
                              BorderRadius.circular(isSelected ? 7 : 10),
                          child: Stack(
                            fit: StackFit.expand,
                            children: [
                              Hero(
                                tag: path,
                                child: Image.file(
                                  File(path),
                                  fit: BoxFit.cover,
                                  cacheWidth: 300,
                                  errorBuilder: (_, __, ___) => Container(
                                    color: Colors.white10,
                                    child: const Icon(
                                      Icons.broken_image_rounded,
                                      color: Colors.white24,
                                    ),
                                  ),
                                ),
                              ),
                              if (isSelected)
                                Container(
                                  color: const Color(0xFFE056FD)
                                      .withValues(alpha: 0.25),
                                ),
                              if (_isSelectionMode)
                                Positioned(
                                  top: 5,
                                  right: 5,
                                  child: AnimatedContainer(
                                    duration:
                                        const Duration(milliseconds: 150),
                                    width: 22,
                                    height: 22,
                                    decoration: BoxDecoration(
                                      shape: BoxShape.circle,
                                      color: isSelected
                                          ? const Color(0xFFE056FD)
                                          : Colors.black54,
                                      border: Border.all(
                                        color: isSelected
                                            ? Colors.white
                                            : Colors.white70,
                                        width: 1.5,
                                      ),
                                    ),
                                    child: isSelected
                                        ? const Icon(Icons.check_rounded,
                                            size: 14, color: Colors.white)
                                        : null,
                                  ),
                                ),
                            ],
                          ),
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    ),
  );
  }
}
