"""Load the supplied CGI PowerPoint theme as a python-pptx presentation template."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib.staticfiles import finders


def open_cgi_presentation_template(presentation_factory):
    """Adapt the Office .thmx package paths into a presentation package."""
    theme_path = finders.find("actions/CGI.thmx")
    if not theme_path:
        raise FileNotFoundError("Le thème PowerPoint CGI est introuvable dans les fichiers statiques.")

    themed_package = BytesIO()
    with ZipFile(theme_path) as source, ZipFile(themed_package, "w", ZIP_DEFLATED) as target:
        for entry in source.infolist():
            data = source.read(entry.filename)
            target_name = entry.filename
            if target_name == "[Content_Types].xml":
                data = data.replace(b"/theme/", b"/ppt/")
            elif target_name == "_rels/.rels":
                data = data.replace(
                    b'Target="theme/theme/themeManager.xml"',
                    b'Target="ppt/presentation.xml"',
                )
            elif target_name.startswith("theme/"):
                target_name = "ppt/" + target_name[len("theme/"):]
            target.writestr(target_name, data)

    themed_package.seek(0)
    return presentation_factory(themed_package)
