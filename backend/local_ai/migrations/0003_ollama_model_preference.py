from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("local_ai", "0002_chat_conversations")]

    operations = [
        migrations.AddField(
            model_name="agentrisksettings",
            name="ollama_model",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
    ]
