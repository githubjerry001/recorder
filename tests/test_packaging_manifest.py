from pathlib import Path
from xml.etree import ElementTree

PACKAGING = Path(__file__).resolve().parents[1] / "packaging" / "windows"
NS = {
    "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
}


def test_appx_manifest_declares_full_trust_desktop_app_with_nested_tiles() -> None:
    root = ElementTree.parse(PACKAGING / "AppxManifest.xml").getroot()
    identity = root.find("f:Identity", NS)
    assert identity is not None
    assert identity.attrib["ProcessorArchitecture"] == "x64"
    assert identity.attrib["Publisher"] == "CN=Recorder Development"

    application = root.find("f:Applications/f:Application", NS)
    assert application is not None
    assert application.attrib["Executable"] == "Recorder\\Recorder.exe"
    assert application.attrib["EntryPoint"] == "Windows.FullTrustApplication"
    visual = application.find("uap:VisualElements", NS)
    assert visual is not None
    # Wide and large tiles belong to DefaultTile, not the VisualElements element.
    assert "Wide310x150Logo" not in visual.attrib
    assert "Square310x310Logo" not in visual.attrib
    tile = visual.find("uap:DefaultTile", NS)
    assert tile is not None
    assert tile.attrib["Wide310x150Logo"] == "Assets\\Wide310x150Logo.png"
    assert tile.attrib["Square310x310Logo"] == "Assets\\Square310x310Logo.png"
    splash = visual.find("uap:SplashScreen", NS)
    assert splash is not None
    assert splash.attrib["Image"] == "Assets\\SplashScreen.png"

    logo_paths = [
        visual.attrib["Square150x150Logo"],
        visual.attrib["Square44x44Logo"],
        tile.attrib["Wide310x150Logo"],
        tile.attrib["Square310x310Logo"],
        splash.attrib["Image"],
    ]
    for relative in logo_paths:
        assert (PACKAGING / relative).is_file(), relative

    capabilities_element = root.find("f:Capabilities", NS)
    assert capabilities_element is not None
    capabilities = list(capabilities_element)
    tags = [element.tag for element in capabilities]
    assert tags == [
        f"{{{NS['f']}}}Capability",
        f"{{{NS['rescap']}}}Capability",
        f"{{{NS['rescap']}}}Capability",
        f"{{{NS['f']}}}DeviceCapability",
    ]
    assert [element.attrib["Name"] for element in capabilities] == [
        "internetClient",
        "runFullTrust",
        "documentsLibrary",
        "microphone",
    ]
