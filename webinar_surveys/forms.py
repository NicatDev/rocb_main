from django import forms

from .models import WebinarSurvey
from .questions import COPY, OPTIONS, QUESTIONS, RATING_FIELDS


class WebinarForm(forms.ModelForm):
    class Meta:
        model = WebinarSurvey
        fields = ('title',)
        labels = {'title': 'Form title'}
        widgets = {'title': forms.TextInput(attrs={'placeholder': 'e.g. Regional webinar evaluation'})}


class ResponseForm(forms.Form):
    comment = forms.CharField(required=False, max_length=2000)

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        copy = COPY[language]
        self.fields['comment'].error_messages['max_length'] = copy['too_long']
        for field, title in zip(RATING_FIELDS, QUESTIONS[language]):
            self.fields[field] = forms.TypedChoiceField(
                label=title, choices=tuple(enumerate(OPTIONS[language], 1)), coerce=int,
                error_messages={'required': copy['required'], 'invalid_choice': copy['required']},
            )

    @property
    def questions(self):
        for number, name in enumerate(RATING_FIELDS, 1):
            field = self[name]
            yield {
                'number': number,
                'name': name,
                'text': field.label,
                'options': field.field.choices,
                'selected': str(field.value()),
                'errors': field.errors,
            }
