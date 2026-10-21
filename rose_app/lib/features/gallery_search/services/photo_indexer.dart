import 'package:google_mlkit_image_labeling/google_mlkit_image_labeling.dart';
import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';
import 'gallery_db.dart';

class PhotoIndexer {
  final _labeler =
      ImageLabeler(options: ImageLabelerOptions(confidenceThreshold: 0.5));
  final _textRecognizer = TextRecognizer();

  Future<void> processAndIndexImage(String imagePath) async {
    try {
      final inputImage = InputImage.fromFilePath(imagePath);

      // 1. Detect objects (e.g., "Dog", "Pet", "Car")
      final List<ImageLabel> labels = await _labeler.processImage(inputImage);
      final List<String> labelTexts = labels.map((l) => l.label).toList();

      // 2. Perform OCR for documents (e.g., "Aadhaar", "Invoice", "Passport")
      final RecognizedText recognizedText =
          await _textRecognizer.processImage(inputImage);
      final String extractedText = recognizedText.text;

      // 3. Save metadata into local SQLite database
      await GalleryDatabase.insertPhoto(imagePath, labelTexts, extractedText);
    } catch (_) {
      // Skip broken or inaccessible images gracefully
    }
  }

  void dispose() {
    _labeler.close();
    _textRecognizer.close();
  }
}
