import 'package:sqflite/sqflite.dart';
import 'package:path/path.dart';

class GalleryDatabase {
  static Database? _database;

  static Future<Database> get database async {
    if (_database != null) return _database!;
    _database = await openDatabase(
      join(await getDatabasesPath(), 'gallery_search.db'),
      onCreate: (db, version) {
        return db.execute(
          'CREATE TABLE photos(path TEXT PRIMARY KEY, labels TEXT, ocrText TEXT)',
        );
      },
      version: 1,
    );
    return _database!;
  }

  static Future<void> insertPhoto(
      String path, List<String> labels, String ocrText) async {
    final db = await database;
    await db.insert(
      'photos',
      {
        'path': path,
        'labels': labels.join(', ').toLowerCase(),
        'ocrText': ocrText.toLowerCase(),
      },
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  static Future<List<String>> searchPhotos(String query) async {
    final db = await database;
    final trimmed = query.trim().toLowerCase();

    if (trimmed.isEmpty) {
      // Empty query -> Return ALL indexed photos ordered by latest
      final List<Map<String, dynamic>> maps = await db.query(
        'photos',
        orderBy: 'path DESC',
      );
      return List.generate(maps.length, (i) => maps[i]['path'] as String);
    }

    // Split query into terms & strip common stopwords
    final stopwords = {
      'my',
      'the',
      'a',
      'an',
      'in',
      'on',
      'at',
      'photo',
      'photos',
      'image',
      'images',
      'picture',
      'pictures',
      'show',
      'find',
      'search'
    };
    final terms = trimmed
        .split(RegExp(r'\s+'))
        .map((t) => t.replaceAll(RegExp(r'[^a-zA-Z0-9]'), ''))
        .where((t) => t.length >= 2 && !stopwords.contains(t))
        .toList();

    if (terms.isEmpty) {
      final searchTerm = '%$trimmed%';
      final List<Map<String, dynamic>> maps = await db.query(
        'photos',
        where: 'labels LIKE ? OR ocrText LIKE ? OR path LIKE ?',
        whereArgs: [searchTerm, searchTerm, searchTerm],
        orderBy: 'path DESC',
      );
      return List.generate(maps.length, (i) => maps[i]['path'] as String);
    }

    final whereClauses = <String>[];
    final whereArgs = <String>[];

    for (final term in terms) {
      final termPattern = '%$term%';
      whereClauses.add('(labels LIKE ? OR ocrText LIKE ? OR path LIKE ?)');
      whereArgs.addAll([termPattern, termPattern, termPattern]);

      // Aadhaar spelling variations (aadhar <-> aadhaar)
      if (term == 'aadhar' || term == 'aadhaar') {
        whereClauses.add('(ocrText LIKE ? OR labels LIKE ?)');
        whereArgs.addAll(['%aadhaar%', '%aadhaar%']);
        whereClauses.add('(ocrText LIKE ? OR labels LIKE ?)');
        whereArgs.addAll(['%aadhar%', '%aadhar%']);
      }
    }

    final List<Map<String, dynamic>> maps = await db.query(
      'photos',
      where: whereClauses.join(' OR '),
      whereArgs: whereArgs,
      orderBy: 'path DESC',
    );

    return List.generate(maps.length, (i) => maps[i]['path'] as String);
  }

  static Future<int> getPhotoCount() async {
    final db = await database;
    final res = await db.rawQuery('SELECT COUNT(*) as count FROM photos');
    return Sqflite.firstIntValue(res) ?? 0;
  }

  static Future<Set<String>> getAllIndexedPaths() async {
    final db = await database;
    final List<Map<String, dynamic>> maps =
        await db.query('photos', columns: ['path']);
    return maps.map((m) => m['path'] as String).toSet();
  }

  static Future<void> clearAll() async {
    final db = await database;
    await db.delete('photos');
  }
}
