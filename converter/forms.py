from django import forms

from .models import ContactMessage


class ContactForm(forms.ModelForm):
    # Hidden trap for spam bots. People never see it.
    website = forms.CharField(required=False)

    class Meta:
        model = ContactMessage
        fields = ['name', 'email', 'topic', 'message']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'in', 'autocomplete': 'name'}),
            'email': forms.EmailInput(attrs={'class': 'in', 'autocomplete': 'email'}),
            'topic': forms.Select(attrs={'class': 'in'}),
            'message': forms.Textarea(attrs={'class': 'in', 'rows': 6}),
        }
        labels = {'name': 'Your name', 'email': 'Your email', 'topic': 'What is it about?', 'message': 'Message'}
