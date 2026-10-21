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
    final searchTerm = '%${query.trim().toLowerCase()}%';

    // Search both image tags ("dog") and OCR document text ("Aadhaar")
    final List<Map<String, dynamic>> maps = await db.query(
      'photos',
      where: 'labels LIKE ? OR ocrText LIKE ? OR path LIKE ?',
      whereArgs: [searchTerm, searchTerm, searchTerm],
    );

    return List.generate(maps.length, (i) => maps[i]['path'] as String);
  }

  static Future<int> getPhotoCount() async {
    final db = await database;
    final res = await db.rawQuery('SELECT COUNT(*) as count FROM photos');
    return Sqflite.firstIntValue(res) ?? 0;
  }
}
