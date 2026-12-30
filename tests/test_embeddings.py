import io
import math
import unittest
from unittest.mock import MagicMock, patch

from scripts import pack_embeddings
from stillbroken import embeddings
from stillbroken.embeddings import encode


def dot(left, right):
    return math.fsum(a * b for a, b in zip(left, right, strict=True))


class EmbeddingTests(unittest.TestCase):
    def test_empty_and_unknown(self):
        for text in ("", "   \r\n", "\x00\ufffd", "[UNK]", "foo💎", "a" * 101):
            with self.subTest(text=text):
                self.assertEqual(encode(text), (0.0,) * 64)
        self.assertEqual(encode("foo💎 file [UNK]"), encode("file"))
        self.assertAlmostEqual(math.hypot(*encode("a" * 100)), 1.0)

    def test_bert_boundaries_and_greedy_subwords(self):
        # des + ##eria + ##li + ##zing, j + ##son, files
        ids = list(embeddings._token_ids("deserializing JSON files"))
        self.assertEqual(ids, [3084, 10616, 2675, 5780, 52, 2391, 5770])
        self.assertEqual(list(embeddings._token_ids("Python_3.12")), [17756, 41, 23, 18, 1266])
        self.assertEqual(list(embeddings._token_ids("[CLS]file[SEP]")), [2, 4377, 3])
        self.assertEqual(list(embeddings._token_ids("中文")), [752, 867])
        self.assertEqual(encode("CAFÉ\tRÉSUMÉ"), encode("cafe\u0301 re\x00sume"))

    def test_pooled_vector_against_original_float_weights(self):
        # Independently sum and normalize the seven F32 rows above plus 5770
        # a second time. This exercises row scales and repeated token weights.
        # fmt: off
        original = (
            0.2496703, -0.1171595, -0.0981940, -0.1265707, 0.0301530, 0.0890438, -0.0690434, -0.3598995,
            -0.4131247, 0.0270414, 0.0836821, 0.1635444, -0.1541506, 0.0299027, 0.2228694, -0.1157653,
            0.1400295, 0.0780729, 0.0424129, 0.0556092, 0.0925313, 0.0268500, 0.1741278, 0.0278598,
            0.0680974, 0.0246214, -0.0195248, 0.0005841, 0.0511571, -0.0168315, -0.0428130, -0.0933963,
            0.1048326, -0.0941762, -0.0439037, -0.0034518, -0.1856299, -0.1092455, -0.1494263, 0.1518369,
            -0.1606026, 0.0245095, -0.0149334, -0.2598323, -0.0253860, -0.0672499, -0.0124587, 0.0414829,
            -0.0979827, -0.0812913, -0.0466823, 0.0373361, 0.1006670, 0.0666748, -0.1197377, 0.0128285,
            -0.0156680, -0.1231322, -0.1233991, 0.0874416, 0.2128081, -0.1264430, -0.0468128, -0.0827597,
        )
        # fmt: on
        vector = encode("deserializing JSON files files")
        self.assertIsInstance(vector, tuple)
        self.assertAlmostEqual(math.hypot(*vector), 1.0)
        self.assertGreater(dot(vector, original), 0.9999)

    def test_related_phrases_rank_above_distractors(self):
        for query, related, distractor in (
            ("network request timed out", "server connection timeout", "font color and style"),
            ("invalid unicode bytes", "text encoding error", "the price of fish"),
            ("doctor", "physician", "river"),
        ):
            with self.subTest(query=query):
                vector = encode(query)
                self.assertGreater(dot(vector, encode(related)), dot(vector, encode(distractor)) + 0.3)

    def test_corrupt_pack_and_source_rejected_before_parsing(self):
        with patch.object(embeddings.resources, "files") as files:
            source = files.return_value.joinpath.return_value
            source.open.return_value = io.BytesIO(bytes(embeddings._SIZE))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                embeddings._model.__wrapped__()  # bypass the cache without mutating it
        directory = MagicMock()
        directory.__truediv__.return_value.open.return_value = io.BytesIO(b"truncated")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            pack_embeddings.float_rows(directory)
