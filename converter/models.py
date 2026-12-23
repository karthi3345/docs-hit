from django.db import models


class ContactMessage(models.Model):
    """A message sent from the Contact us page."""

    class Topic(models.TextChoices):
        HELP = 'help', 'Help with a file'
        BUG = 'bug', 'Report a problem'
        BUSINESS = 'business', 'Business enquiry'
        OTHER = 'other', 'Something else'

    name = models.CharField(max_length=100)
    email = models.EmailField()
    topic = models.CharField(max_length=20, choices=Topic.choices, default=Topic.HELP)
    message = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)
    handled = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name}: {self.get_topic_display()}'
