from django.core.exceptions import ValidationError


def validate_ascii(value: str):
    """Refuse anything but ASCII.

    prod_mail is latin1, and postfix's lookup of an address outside it fails, which makes
    smtpd answer 451 to every recipient for a minute. Internationalized domains go in as
    punycode, which is ASCII.
    """
    if not value.isascii():
        raise ValidationError(
            "Use ASCII only; write an internationalized domain in punycode (xn--).", code="ascii"
        )
