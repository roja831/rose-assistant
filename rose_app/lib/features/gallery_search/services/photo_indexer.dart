import 'package:google_mlkit_image_labeling/google_mlkit_image_labeling.dart';
import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';
import 'gallery_db.dart';

class PhotoIndexer {
  final _labeler = ImageLabeler(
    options: ImageLabelerOptions(confidenceThreshold: 0.25),
  );
  final _textRecognizer = TextRecognizer();

  Future<void> processAndIndexImage(String imagePath) async {
    try {
      final inputImage = InputImage.fromFilePath(imagePath);

      // 1. Detect objects (e.g. "Dog", "Pet", "Car", "Document")
      final List<ImageLabel> labels = await _labeler.processImage(inputImage);
      final List<String> labelTexts =
          labels.map((l) => l.label.toLowerCase()).toList();

      // Expand synonyms to maximize match rates for common searches
      final expandedLabels = <String>{...labelTexts};
      for (final l in labelTexts) {
        if (l.contains('dog') || l.contains('canine')) {
          expandedLabels.addAll(['dog', 'dogs', 'pet', 'animal', 'puppy']);
        } else if (l.contains('cat') || l.contains('feline')) {
          expandedLabels.addAll(['cat', 'cats', 'pet', 'animal', 'kitten']);
        } else if (l.contains('car') ||
            l.contains('vehicle') ||
            l.contains('automobile')) {
          expandedLabels.addAll(['car', 'cars', 'vehicle', 'auto', 'drive']);
        } else if (l.contains('document') ||
            l.contains('paper') ||
            l.contains('text') ||
            l.contains('receipt')) {
          expandedLabels.addAll([
            'document',
            'paper',
            'card',
            'id',
            'receipt',
            'invoice',
            'bill',
            'aadhaar',
            'pan'
          ]);
        } else if (l.contains('food') ||
            l.contains('dish') ||
            l.contains('cuisine') ||
            l.contains('meal')) {
          expandedLabels.addAll(['food', 'dish', 'meal', 'lunch', 'dinner']);
        }
      }

      // 2. Perform OCR for text inside document photos (e.g., "Aadhaar", "PAN", "Invoice")
      final RecognizedText recognizedText =
          await _textRecognizer.processImage(inputImage);
      final String extractedText = recognizedText.text;

      // 3. Save metadata into local SQLite database
      await GalleryDatabase.insertPhoto(
          imagePath, expandedLabels.toList(), extractedText);
    } catch (_) {
      // Fallback: insert photo path so it's still searchable by filename
      await GalleryDatabase.insertPhoto(
          imagePath, ['photo', 'image', 'picture'], '');
    }
  }

  void dispose() {
    _labeler.close();
    _textRecognizer.close();
  }
}
