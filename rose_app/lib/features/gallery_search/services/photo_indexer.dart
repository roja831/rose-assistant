import 'package:google_mlkit_image_labeling/google_mlkit_image_labeling.dart';
import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';
import 'gallery_db.dart';

class PhotoIndexer {
  final _labeler = ImageLabeler(
    options: ImageLabelerOptions(confidenceThreshold: 0.25),
  );
  final _textRecognizer = TextRecognizer();

  Future<void> processAndIndexImage(String imagePath) async {
    final expandedLabels = <String>{'photo', 'image', 'picture'};
    String extractedText = '';

    // 1. Extract words from filename (e.g. "IMG_2024_Dog", "Aadhaar_Card")
    try {
      final fileName = imagePath.split(RegExp(r'[\\/]')).last.toLowerCase();
      final nameTokens = fileName
          .split(RegExp(r'[^a-zA-Z0-9]+'))
          .where((t) => t.length >= 3 && !RegExp(r'^\d+$').hasMatch(t));
      expandedLabels.addAll(nameTokens);
    } catch (_) {}

    try {
      final inputImage = InputImage.fromFilePath(imagePath);

      // 2. Detect objects / labels (e.g. "Dog", "Pet", "Car", "Food")
      try {
        final List<ImageLabel> labels = await _labeler.processImage(inputImage);
        final List<String> labelTexts =
            labels.map((l) => l.label.toLowerCase()).toList();
        expandedLabels.addAll(labelTexts);

        // Expand synonyms to maximize match rates for common searches
        for (final l in labelTexts) {
          if (l.contains('dog') ||
              l.contains('canine') ||
              l.contains('hound') ||
              l.contains('retriever') ||
              l.contains('terrier') ||
              l.contains('canidae') ||
              l.contains('puppy') ||
              l.contains('carnivore')) {
            expandedLabels.addAll(['dog', 'dogs', 'pet', 'animal', 'puppy']);
          } else if (l.contains('cat') ||
              l.contains('feline') ||
              l.contains('kitten') ||
              l.contains('felidae')) {
            expandedLabels.addAll(['cat', 'cats', 'pet', 'animal', 'kitten']);
          } else if (l.contains('car') ||
              l.contains('vehicle') ||
              l.contains('automobile') ||
              l.contains('automotive') ||
              l.contains('wheel') ||
              l.contains('sedan') ||
              l.contains('truck')) {
            expandedLabels.addAll(['car', 'cars', 'vehicle', 'auto', 'drive']);
          } else if (l.contains('document') ||
              l.contains('paper') ||
              l.contains('text') ||
              l.contains('receipt') ||
              l.contains('invoice') ||
              l.contains('bill') ||
              l.contains('font') ||
              l.contains('poster') ||
              l.contains('ticket')) {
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
              l.contains('meal') ||
              l.contains('recipe') ||
              l.contains('ingredient') ||
              l.contains('plate')) {
            expandedLabels.addAll(['food', 'dish', 'meal', 'lunch', 'dinner']);
          } else if (l.contains('person') ||
              l.contains('people') ||
              l.contains('human') ||
              l.contains('face') ||
              l.contains('selfie')) {
            expandedLabels.addAll(['person', 'people', 'selfie', 'face']);
          }
        }
      } catch (_) {}

      // 3. Perform OCR for text inside document photos (e.g. "Aadhaar", "PAN", "Invoice")
      try {
        final RecognizedText recognizedText =
            await _textRecognizer.processImage(inputImage);
        extractedText = recognizedText.text;

        final lowerText = extractedText.toLowerCase();
        if (lowerText.contains('aadhaar') ||
            lowerText.contains('aadhar') ||
            lowerText.contains('unique identification') ||
            lowerText.contains('mera aadhaar')) {
          expandedLabels
              .addAll(['aadhaar', 'aadhar', 'id', 'card', 'document']);
        }
        if (lowerText.contains('pan card') ||
            lowerText.contains('income tax department') ||
            lowerText.contains('permanent account number')) {
          expandedLabels
              .addAll(['pan', 'pan card', 'id', 'card', 'document']);
        }
        if (lowerText.contains('driving licence') ||
            lowerText.contains('driving license')) {
          expandedLabels
              .addAll(['license', 'licence', 'driving', 'id', 'card']);
        }
        if (lowerText.contains('invoice') ||
            lowerText.contains('tax invoice') ||
            lowerText.contains('bill to') ||
            lowerText.contains('receipt')) {
          expandedLabels.addAll(['invoice', 'bill', 'receipt', 'document']);
        }
      } catch (_) {}

      // 4. Save metadata into local SQLite database
      await GalleryDatabase.insertPhoto(
          imagePath, expandedLabels.toList(), extractedText);
    } catch (_) {
      // Fallback: insert photo path so it's still searchable by filename
      await GalleryDatabase.insertPhoto(
          imagePath, expandedLabels.toList(), extractedText);
    }
  }

  void dispose() {
    _labeler.close();
    _textRecognizer.close();
  }
}
