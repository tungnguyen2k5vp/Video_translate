import unittest

from app.utils import extract_youtube_video_id, parse_video_source, seconds_to_vtt_timestamp


class ExtractYoutubeVideoIdTests(unittest.TestCase):
    def test_common_url_formats(self):
        expected = "dQw4w9WgXcQ"
        values = [
            expected,
            f"https://www.youtube.com/watch?v={expected}",
            f"https://youtu.be/{expected}?si=abc",
            f"https://www.youtube.com/shorts/{expected}",
            f"https://www.youtube.com/embed/{expected}",
            f"https://www.youtube.com/live/{expected}?feature=share",
        ]
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(extract_youtube_video_id(value), expected)

    def test_rejects_non_youtube_url(self):
        with self.assertRaises(ValueError):
            extract_youtube_video_id("https://example.com/watch?v=dQw4w9WgXcQ")


class VttTimestampTests(unittest.TestCase):
    def test_formats_timestamp(self):
        self.assertEqual(seconds_to_vtt_timestamp(3661.234), "01:01:01.234")


class VideoSourceTests(unittest.TestCase):
    def test_normalizes_douyin_jingxuan_modal_url(self):
        source = parse_video_source(
            "https://www.douyin.com/jingxuan?modal_id=7635097254491251362"
        )

        self.assertEqual(source.platform, "douyin")
        self.assertEqual(source.source_id, "7635097254491251362")
        self.assertEqual(
            source.url,
            "https://www.douyin.com/video/7635097254491251362",
        )

    def test_normalizes_douyin_share_video_url(self):
        source = parse_video_source(
            "https://www.iesdouyin.com/share/video/7635097254491251362/"
        )

        self.assertEqual(source.source_id, "7635097254491251362")
        self.assertEqual(
            source.url,
            "https://www.douyin.com/video/7635097254491251362",
        )

    def test_different_douyin_modal_ids_stay_distinct(self):
        first = parse_video_source(
            "https://www.douyin.com/jingxuan/sports?modal_id=7652664561425812777"
        )
        second = parse_video_source(
            "https://www.douyin.com/jingxuan?modal_id=7635097254491251362"
        )

        self.assertNotEqual(first.source_id, second.source_id)
        self.assertNotEqual(first.url, second.url)
        self.assertEqual(first.url, "https://www.douyin.com/video/7652664561425812777")

    def test_identifies_popular_video_platforms(self):
        cases = {
            "https://www.tiktok.com/@demo/video/123456": "tiktok",
            "https://www.douyin.com/video/123456": "douyin",
            "https://www.facebook.com/reel/123456": "facebook",
            "https://www.instagram.com/reel/ABC123/": "instagram",
            "https://vimeo.com/123456": "vimeo",
        }
        for url, platform in cases.items():
            with self.subTest(url=url):
                source = parse_video_source(url)
                self.assertEqual(source.platform, platform)
                self.assertTrue(source.source_id.startswith(f"{platform}-"))

    def test_rejects_local_and_credential_urls(self):
        values = [
            "http://127.0.0.1/video.mp4",
            "http://localhost/video.mp4",
            "https://user:secret@example.com/video",
        ]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_video_source(value)


if __name__ == "__main__":
    unittest.main()
