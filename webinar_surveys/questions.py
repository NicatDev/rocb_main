"""Fixed question and option text from the supplied bilingual survey."""

QUESTIONS = {
    'en': (
        'The topic of the webinar was relevant and useful for my work.',
        'The content of the webinar was well organized.',
        'The topic was presented effectively.',
        'The expert(s)/speaker(s) were knowledgeable.',
        'Time management of the webinar was satisfactory.',
        'The technical quality (Zoom connection, sound, simultaneous interpretation) was satisfactory.',
        'As a result of this webinar, I gained new knowledge that I can apply in my work.',
        'The webinar met my expectations.',
        'I would like to attend events like this one in the future.',
    ),
    'ru': (
        'Тема вебинара была актуальной и полезной для моей работы.',
        'Содержание вебинара было хорошо организовано.',
        'Тема была представлена эффективно.',
        'Эксперт(ы)/спикер(ы) были достаточно компетентны.',
        'Управление временем на вебинаре было удовлетворительным.',
        'Техническое качество (подключение к Zoom, звук, синхронный перевод) было удовлетворительным.',
        'В результате этого вебинара я приобрёл(а) новые знания, которые смогу применить в своей работе.',
        'Вебинар оправдал мои ожидания.',
        'Я хотел(а) бы посещать подобные мероприятия и в будущем.',
    ),
}

OPTIONS = {
    'en': ('Strongly Disagree', 'Disagree', 'Neutral', 'Agree', 'Strongly Agree'),
    'ru': ('Категорически не согласен', 'Не согласен', 'Нейтральное мнение', 'Согласен', 'Полностью согласен'),
}

COPY = {
    'en': {
        'heading': 'Evaluation survey',
        'anonymous': 'Your answers are anonymous. Please leave names and contact details out of comments.',
        'instructions': 'Choose one answer per statement.',
        'comment': 'Comments and suggestions (optional):',
        'submit': 'Submit',
        'thanks': 'Thank you for your feedback',
        'saved': 'Your anonymous response has been recorded.',
        'webinar': 'Open webinar link',
        'required': 'Select one answer for this statement.',
        'too_long': 'Keep your comment within 2,000 characters.',
        'errors': 'Review the highlighted answers and submit again.',
        'expired': 'The form expired. Your answers are still here. Submit again to send them.',
        'language': 'Survey language',
    },
    'ru': {
        'heading': 'Опрос по оценке',
        'anonymous': 'Ваши ответы анонимны. Пожалуйста, не указывайте имена и контактные данные в комментариях.',
        'instructions': 'Выберите один ответ для каждого утверждения.',
        'comment': 'Комментарии и предложения (по желанию):',
        'submit': 'Отправить',
        'thanks': 'Спасибо за ваш отзыв',
        'saved': 'Ваш анонимный ответ сохранён.',
        'webinar': 'Открыть ссылку на вебинар',
        'required': 'Выберите один ответ для этого утверждения.',
        'too_long': 'Комментарий должен содержать не более 2 000 символов.',
        'errors': 'Проверьте выделенные ответы и отправьте форму повторно.',
        'expired': 'Срок действия формы истёк. Ваши ответы сохранены на странице. Отправьте их ещё раз.',
        'language': 'Язык опроса',
    },
}

RATING_FIELDS = tuple(f'q{number}' for number in range(1, len(QUESTIONS['en']) + 1))
