from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from photoapp.admin import send_bulk_email

class SendBulkEmailTests(SimpleTestCase):
    @patch("photoapp.admin.render_to_string")
    @patch("photoapp.admin.EmailMultiAlternatives")
    def test_send_bulk_email_sends_only_valid_recipients(
        self,
        mock_email_class,
        mock_render_to_string,
    ):
        recipients = [
            "ashwin_rangani@yahoo.com",
            "invalid-email",
            "ashwyn.rangani@gmail.com",
            "",
            None,
        ]

        mock_render_to_string.return_value = "<h1>Test HTML</h1>"

        mock_email = MagicMock()
        mock_email_class.return_value = mock_email

        count = send_bulk_email(
            "New update",
            "We have a new update for you.",
            recipients,
            from_email="noreply@example.com",
        )

        self.assertEqual(count, 2)

        mock_email_class.assert_called_once_with(
            subject="New update",
            body="Test HTML",
            from_email="noreply@example.com",
            to=[
                "ashwin_rangani@yahoo.com",
                "ashwyn.rangani@gmail.com",
            ],
        )

        mock_email.attach_alternative.assert_called_once_with(
            "<h1>Test HTML</h1>",
            "text/html",
        )

        mock_email.send.assert_called_once_with(
            fail_silently=False,
        )

    @patch("photoapp.admin.EmailMultiAlternatives")
    def test_send_bulk_email_returns_zero_for_no_valid_recipients(
        self,
        mock_email_class,
    ):
        recipients = [
            "invalid-email",
            "",
            None,
        ]

        count = send_bulk_email(
            "Subject",
            "Message",
            recipients,
        )

        self.assertEqual(count, 0)

        mock_email_class.assert_not_called()

