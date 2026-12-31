#include "config.h"

#define OSD_TIMEOUT 8000

#if ENABLE_WIFI
#include <ESP8266WiFi.h>
#endif
#include "FS.h"
#include <LittleFS.h>
#include "OLEDMenuImplementation.h"
#include "options.h"
#include "tv5725.h"
#include "slot.h"
#if ENABLE_WIFI
#include "src/WebSockets.h"
#include "src/WebSocketsServer.h"
#endif
#include "fonts.h"
#include "OSDManager.h"
#include "OLEDIconAnimations.h"

typedef TV5725<GBS_ADDR> GBS;
extern void applyPresets(uint8_t videoMode);
extern void setOutModeHdBypass(bool bypass);
extern void saveUserPrefs();
extern float getOutputFrameRate();
extern void loadDefaultUserOptions();
extern uint8_t getVideoMode();
extern runTimeOptions *rto;
extern userOptions *uopt;
extern String slotIndexMap;
#if ENABLE_WIFI
extern const char *ap_ssid;
extern const char *ap_password;
extern const char *device_hostname_full;
extern WebSocketsServer webSocket;
#endif
extern OLEDMenuManager oledMenu;
extern OSDManager osdManager;
unsigned long oledMenuFreezeStartTime;
unsigned long oledMenuFreezeTimeoutInMS;

bool resolutionMenuHandler(OLEDMenuManager *manager, OLEDMenuItem *item, OLEDMenuNav, bool isFirstTime)
{
    if (!isFirstTime) {
        if (millis() - oledMenuFreezeStartTime >= oledMenuFreezeTimeoutInMS) {
            manager->unfreeze();
        }
        return false;
    }
    oledMenuFreezeTimeoutInMS = 1000; // freeze for 1s
    oledMenuFreezeStartTime = millis();
    OLEDDisplay *display = manager->getDisplay();
    display->clear();
    display->setColor(OLEDDISPLAY_COLOR::WHITE);
    display->setFont(ArialMT_Plain_16);
    display->setTextAlignment(OLEDDISPLAY_TEXT_ALIGNMENT::TEXT_ALIGN_CENTER);
    display->drawString(OLED_MENU_WIDTH / 2, 16, item->str);
    display->drawXbm((OLED_MENU_WIDTH - TEXT_LOADED_WIDTH) / 2, OLED_MENU_HEIGHT / 2, IMAGE_ITEM(TEXT_LOADED));
    display->display();
    uint8_t videoMode = getVideoMode();
    PresetPreference preset = PresetPreference::Output1080P;
    switch (item->tag) {
        case MT_1280x960:
            preset = PresetPreference::Output960P;
            break;
        case MT1280x1024:
            preset = PresetPreference::Output1024P;
            break;
        case MT1280x720:
            preset = PresetPreference::Output720P;
            break;
        case MT1920x1080:
            preset = PresetPreference::Output1080P;
            break;
        case MT_480s576:
            preset = PresetPreference::Output480P;
            break;
        case MT_DOWNSCALE:
            preset = PresetPreference::OutputDownscale;
            break;
        case MT_BYPASS:
            preset = PresetPreference::OutputBypass;
            break;
        default:
            break;
    }
    if (videoMode == 0 && GBS::STATUS_SYNC_PROC_HSACT::read()) {
        videoMode = rto->videoStandardInput;
    }
    if (item->tag != MT_BYPASS) {
        uopt->presetPreference = preset;
        rto->useHdmiSyncFix = 1;
        if (rto->videoStandardInput == 14) {
            rto->videoStandardInput = 15;
        } else {
            applyPresets(videoMode);
        }
    } else {
        setOutModeHdBypass(false);
        uopt->presetPreference = preset;
        if (rto->videoStandardInput != 15) {
            rto->autoBestHtotalEnabled = 0;
            if (rto->applyPresetDoneStage == 11) {
                rto->applyPresetDoneStage = 1;
            } else {
                rto->applyPresetDoneStage = 10;
            }
        } else {
            rto->applyPresetDoneStage = 1;
        }
    }
    saveUserPrefs();
    manager->freeze();
    return false;
}
bool presetSelectionMenuHandler(OLEDMenuManager *manager, OLEDMenuItem *item, OLEDMenuNav, bool isFirstTime)
{
    if (!isFirstTime) {
        if (millis() - oledMenuFreezeStartTime >= oledMenuFreezeTimeoutInMS) {
            manager->unfreeze();
        }
        return false;
    }
    OLEDDisplay *display = manager->getDisplay();
    display->clear();
    display->setColor(OLEDDISPLAY_COLOR::WHITE);
    display->setFont(ArialMT_Plain_16);
    display->setTextAlignment(OLEDDISPLAY_TEXT_ALIGNMENT::TEXT_ALIGN_CENTER);
    display->drawString(OLED_MENU_WIDTH / 2, 16, item->str);
    display->drawXbm((OLED_MENU_WIDTH - TEXT_LOADED_WIDTH) / 2, OLED_MENU_HEIGHT / 2, IMAGE_ITEM(TEXT_LOADED));
    display->display();
    uopt->presetSlot = (Ascii8)slotIndexMap[item->tag];
    uopt->presetPreference = PresetPreference::OutputCustomized;
    saveUserPrefs();
    if (rto->videoStandardInput == 14) {
        // vga upscale path: let synwatcher handle it
        rto->videoStandardInput = 15;
    } else {
        // normal path
        applyPresets(rto->videoStandardInput);
    }
    saveUserPrefs();
    manager->freeze();
    oledMenuFreezeTimeoutInMS = 2000;
    oledMenuFreezeStartTime = millis();

    return false;
}
bool presetsCreationMenuHandler(OLEDMenuManager *manager, OLEDMenuItem *item, OLEDMenuNav, bool)
{
    // menu items only keep a pointer to their text, so it must outlive this call
    static char itemNames[OLED_MENU_MAX_SUBITEMS_NUM][sizeof(SlotMeta::name)];
    SlotMetaArray slotsObject;
    File slotsBinaryFileRead = LittleFS.open(SLOTS_FILE, "r");
    manager->clearSubItems(item);
    bool slotsRead = false;
    if (slotsBinaryFileRead) {
        slotsRead = slotsBinaryFileRead.read((byte *)&slotsObject, sizeof(slotsObject)) == (int)sizeof(slotsObject);
        slotsBinaryFileRead.close();
    }
    if (slotsRead) {

        // List named slots alphabetically instead of storage/save order.
        const SlotMeta *named[SLOTS_TOTAL];
        int numNamed = 0;
        for (int i = 0; i < SLOTS_TOTAL; ++i) {
            const SlotMeta &slot = slotsObject.slot[i];
            if (strcmp(EMPTY_SLOT_NAME, slot.name) == 0 || !strlen(slot.name)) {
                continue;
            }
            named[numNamed++] = &slot;
        }
        qsort(named, numNamed, sizeof(named[0]), [](const void *a, const void *b) {
            const SlotMeta *slotA = *(const SlotMeta *const *)a;
            const SlotMeta *slotB = *(const SlotMeta *const *)b;
            return strcasecmp(slotA->name, slotB->name);
        });

        // Never try to register more than OLED_MENU_MAX_SUBITEMS_NUM items
        // total: registerItem() enforces that limit by halting the device,
        // it does not truncate. When everything doesn't fit, reserve the
        // last slot for the "too many presets" indicator instead of
        // registering a 17th (or later) item on top of a full menu.
        bool tooMany = numNamed > OLED_MENU_MAX_SUBITEMS_NUM;
        int limit = tooMany ? (OLED_MENU_MAX_SUBITEMS_NUM - 1) : numNamed;
        for (int i = 0; i < limit; ++i) {
            strlcpy(itemNames[i], named[i]->name, sizeof(itemNames[i]));
            // tag = position in the table; the stored .slot can be stale in
            // files written by older versions after a preset was removed
            manager->registerItem(item, named[i] - slotsObject.slot, itemNames[i], presetSelectionMenuHandler, nullptr, TEXT_ALIGN_LEFT);
        }
        if (tooMany) {
            manager->registerItem(item, 0, IMAGE_ITEM(TEXT_TOO_MANY_PRESETS));
        }
    }

    if (!item->numSubItem) {
        manager->registerItem(item, 0, IMAGE_ITEM(TEXT_NO_PRESETS));
    }
    return true;
}
bool resetMenuHandler(OLEDMenuManager *manager, OLEDMenuItem *item, OLEDMenuNav, bool isFirstTime)
{
    if (!isFirstTime) {
        // not precise
        if (millis() - oledMenuFreezeStartTime >= oledMenuFreezeTimeoutInMS) {
            manager->unfreeze();
            ESP.reset();
            return false;
        }
        return false;
    }

    OLEDDisplay *display = manager->getDisplay();
    display->clear();
    display->setColor(OLEDDISPLAY_COLOR::WHITE);
    switch (item->tag) {
        case MT_RESET_GBS:
            display->drawXbm(CENTER_IMAGE(TEXT_RESETTING_GBS));
            break;
        case MT_RESTORE_FACTORY:
            display->drawXbm(CENTER_IMAGE(TEXT_RESTORING));
            break;
#if ENABLE_WIFI
        case MT_RESET_WIFI:
            display->drawXbm(CENTER_IMAGE(TEXT_RESETTING_WIFI));
            break;
#endif
    }
    display->display();
#if ENABLE_WIFI
    webSocket.close();
#endif
    delay(50);
    switch (item->tag) {
#if ENABLE_WIFI
        case MT_RESET_WIFI:
            WiFi.disconnect();
            break;
#endif
        case MT_RESTORE_FACTORY:
            loadDefaultUserOptions();
            saveUserPrefs();
            break;
    }
    manager->freeze();
    oledMenuFreezeStartTime = millis();
    oledMenuFreezeTimeoutInMS = 2000; // freeze for 2 seconds
    return false;
}
// Slot files (slots.bin, slot_icons.bin) are indexed 0..SLOTS_TOTAL-1, but
// uopt->presetSlot stores the slot as its character in slotIndexMap (see
// presetSelectionMenuHandler/presetsCreationMenuHandler below). slotIndexMap
// covers all SLOTS_TOTAL (72) slots -- A-Z, a-z, 0-9 and a handful of
// symbols -- unlike the plain 'A' + index arithmetic this used to do, which
// only mapped correctly for the first 26 slots. Returns -1 when no custom
// preset is active or the letter is out of range.
static int getActivePresetSlotIndex()
{
    if (uopt->presetPreference != PresetPreference::OutputCustomized) {
        return -1;
    }
    return slotIndexMap.indexOf((char)uopt->presetSlot);
}

// Looks up the name of the currently active custom preset slot straight from
// /slots.bin. Returns false (leaving outName untouched) when no custom
// preset is active or the slot has no name, so callers fall back to the
// normal resolution text.
static bool getActivePresetName(char *outName, size_t outSize)
{
    int index = getActivePresetSlotIndex();
    if (index < 0) {
        return false;
    }
    File f = LittleFS.open(SLOTS_FILE, "r");
    if (!f) {
        return false;
    }
    SlotMeta slot;
    bool found = false;
    if (f.seek(index * sizeof(SlotMeta)) && f.read((byte *)&slot, sizeof(slot)) == (int)sizeof(slot)) {
        if (strlen(slot.name) && strcmp(EMPTY_SLOT_NAME, slot.name) != 0) {
            strncpy(outName, slot.name, outSize - 1);
            outName[outSize - 1] = 0;
            found = true;
        }
    }
    f.close();
    return found;
}

// Looks up the console icon id (as chosen in the webui's icon picker,
// stored 1 byte per slot in /slot_icons.bin) for the currently active
// custom preset slot. Returns 0 (generic/no icon) when no custom preset is
// active or the file/entry doesn't exist.
static uint8_t getActivePresetIconId()
{
    int index = getActivePresetSlotIndex();
    if (index < 0) {
        return 0;
    }
    File f = LittleFS.open(SLOT_ICONS_FILE, "r");
    if (!f) {
        return 0;
    }
    uint8_t iconId = 0;
    if (f.seek(index)) {
        int b = f.read();
        if (b >= 0) {
            iconId = (uint8_t)b;
        }
    }
    f.close();
    return iconId;
}

// Simple vector gamepad glyph (capsule body with a D-pad and two face buttons
// "punched" out in black) used as the generic "custom preset loaded" icon on
// the OLED status screen. No per-console art exists yet, so every preset
// currently shows this same glyph in icon mode.
static void drawPresetGlyph(OLEDDisplay &display, int16_t x, int16_t y)
{
    const int16_t w = 30;
    const int16_t h = 14;
    display.setColor(OLEDDISPLAY_COLOR::WHITE);
    display.fillRect(x + 7, y, w - 14, h);
    display.fillCircle(x + 7, y + h / 2, h / 2);
    display.fillCircle(x + w - 7, y + h / 2, h / 2);
    display.setColor(OLEDDISPLAY_COLOR::BLACK);
    display.fillRect(x + 5, y + h / 2 - 1, 5, 2);  // D-pad, horizontal bar
    display.fillRect(x + 6, y + h / 2 - 2, 2, 4);  // D-pad, vertical bar
    display.fillCircle(x + w - 10, y + h / 2 - 3, 1); // face button
    display.fillCircle(x + w - 5, y + h / 2 + 2, 1);  // face button
    display.setColor(OLEDDISPLAY_COLOR::WHITE);
}
bool currentSettingHandler(OLEDMenuManager *manager, OLEDMenuItem *, OLEDMenuNav nav, bool isFirstTime)
{
    static unsigned long lastUpdateTime = 0;
    if (isFirstTime) {
        lastUpdateTime = 0;
        oledMenuFreezeStartTime = millis();
        oledMenuFreezeTimeoutInMS = 2000; // freeze for 2 seconds if no input
        manager->freeze();
    } else if (nav != OLEDMenuNav::IDLE) {
        manager->unfreeze();
        return false;
    }
    if (millis() - lastUpdateTime <= 200) {
        return false;
    }
    OLEDDisplay &display = *manager->getDisplay();
    display.clear();
    display.setColor(OLEDDISPLAY_COLOR::WHITE);
    display.setFont(ArialMT_Plain_16);
    if (rto->sourceDisconnected || !rto->boardHasPower) {
        if (millis() - oledMenuFreezeStartTime >= oledMenuFreezeTimeoutInMS) {
            manager->unfreeze();
            return false;
        }
        display.setTextAlignment(OLEDDISPLAY_TEXT_ALIGNMENT::TEXT_ALIGN_CENTER);
        display.drawXbm(CENTER_IMAGE(TEXT_NO_INPUT));
    } else {
        // TODO translations
        boolean vsyncActive = 0;
        boolean hsyncActive = 0;
        float ofr = getOutputFrameRate();
        uint8_t currentInput = GBS::ADC_INPUT_SEL::read();
        rto->presetID = GBS::GBS_PRESET_ID::read();

        const char *resolutionText;
        if (rto->presetID == 0x01 || rto->presetID == 0x11) {
            resolutionText = "1280x960";
        } else if (rto->presetID == 0x02 || rto->presetID == 0x12) {
            resolutionText = "1280x1024";
        } else if (rto->presetID == 0x03 || rto->presetID == 0x13) {
            resolutionText = "1280x720";
        } else if (rto->presetID == 0x05 || rto->presetID == 0x15) {
            resolutionText = "1920x1080";
        } else if (rto->presetID == 0x06 || rto->presetID == 0x16) {
            resolutionText = "Downscale";
        } else if (rto->presetID == 0x04) {
            resolutionText = "720x480";
        } else if (rto->presetID == 0x14) {
            resolutionText = "768x576";
        } else {
            resolutionText = "bypass";
        }

        // "OSD status display" (idea from OSSC): flash the new video format
        // for a few seconds whenever it changes, instead of just silently
        // updating the idle screen. isFirstTime just seeds the tracker
        // (entering this screen isn't itself a "change").
        static uint8_t lastKnownPresetID = 0xFF;
        static unsigned long formatBannerUntil = 0;
        if (isFirstTime) {
            lastKnownPresetID = rto->presetID;
        } else if (rto->presetID != lastKnownPresetID) {
            lastKnownPresetID = rto->presetID;
            formatBannerUntil = millis() + 3000;
        }

        display.setFont(URW_Gothic_L_Book_20);

        if (millis() < formatBannerUntil) {
            display.setTextAlignment(TEXT_ALIGN_CENTER);
            display.drawString(OLED_MENU_WIDTH / 2, 2, "Formato mudou");
            display.drawString(OLED_MENU_WIDTH / 2, 24, resolutionText);
            display.setFont(DejaVu_Sans_Mono_12);
            display.drawString(OLED_MENU_WIDTH / 2, 48, String(ofr, 3) + "Hz");
            display.display();
            lastUpdateTime = millis();
            return false;
        }

        display.setTextAlignment(TEXT_ALIGN_LEFT);

        char activePresetName[sizeof(SlotMeta::name)];
        bool showActivePreset = getActivePresetName(activePresetName, sizeof(activePresetName));

        if (showActivePreset && uopt->oledPresetDisplayMode == 1) {
            drawPresetGlyph(display, 0, 3);
        } else if (showActivePreset) {
            display.drawString(0, 0, activePresetName);
        } else {
            display.drawString(0, 0, resolutionText);
        }

        display.drawString(0, 20, String(ofr, 5) + "Hz");

        if (currentInput == 1) {
            display.drawString(0, 41, "RGB");
        } else {
            display.drawString(0, 41, "YpBpR");
        }

        if (currentInput == 1) {
            vsyncActive = GBS::STATUS_SYNC_PROC_VSACT::read();
            if (vsyncActive) {
                display.drawString(70, 41, "V");
                hsyncActive = GBS::STATUS_SYNC_PROC_HSACT::read();
                if (hsyncActive) {
                    display.drawString(53, 41, "H");
                }
            }
        }
    }
    display.display();
    lastUpdateTime = millis();

    return false;
}

// Screensaver hook (see OLEDMenuManager::drawScreenSaver()): while a custom
// preset with a known icon animation is active, cycles through that icon's
// frames at a random position each redraw (same anti-burn-in behavior as
// the default screensaver) instead of the generic bouncing text. Falls
// back to the default (returns false) for fixed-resolution presets or
// icons that don't have an animation yet.
// Screensaver in "Icone" mode: cycles the active preset's icon animation
// (if one exists yet) at a random position, same anti-burn-in behavior as
// the default screensaver.
static bool presetIconScreenSaver(OLEDDisplay *display)
{
    const IconAnimation *anim = findIconAnimation(getActivePresetIconId());
    if (!anim || !anim->frameCount) {
        return false;
    }
    static uint8_t frame = 0;
    frame = (frame + 1) % anim->frameCount;
    int16_t maxX = OLED_MENU_WIDTH - anim->width;
    int16_t maxY = OLED_MENU_HEIGHT - anim->height;
    int16_t x = maxX > 0 ? rand() % maxX : 0;
    int16_t y = maxY > 0 ? rand() % maxY : 0;
    display->drawXbm(x, y, anim->width, anim->height, anim->frames[frame]);
    return true;
}

// Screensaver in "Nome" mode: bounces the active preset's name around the
// screen instead, same anti-burn-in random positioning.
static bool presetNameScreenSaver(OLEDDisplay *display)
{
    char name[sizeof(SlotMeta::name)];
    if (!getActivePresetName(name, sizeof(name))) {
        return false;
    }
    display->setTextAlignment(TEXT_ALIGN_LEFT);

    // Try progressively smaller fonts until the whole name fits on screen,
    // instead of always using the biggest one and letting long names (e.g.
    // "Super Nintendo") get clipped on the right edge.
    struct FontOption
    {
        const uint8_t *font;
        int16_t height;
    };
    static const FontOption fontOptions[] = {
        {URW_Gothic_L_Book_20, 25},
        {URW_Gothic_L_Book_14, 18},
        {DejaVu_Sans_Mono_12, 15},
        {DejaVu_Sans_Mono_10, 13},
    };
    const int fontOptionsCount = sizeof(fontOptions) / sizeof(fontOptions[0]);
    size_t nameLen = strlen(name);
    const uint8_t *chosenFont = fontOptions[fontOptionsCount - 1].font;
    int16_t chosenHeight = fontOptions[fontOptionsCount - 1].height;
    int16_t textWidth = 0;
    for (int i = 0; i < fontOptionsCount; ++i) {
        display->setFont(fontOptions[i].font);
        int16_t width = (int16_t)display->getStringWidth(name, nameLen);
        chosenFont = fontOptions[i].font;
        chosenHeight = fontOptions[i].height;
        textWidth = width;
        if (width <= OLED_MENU_WIDTH) {
            break;
        }
        // else: doesn't fit yet, try the next (smaller) font; if this was
        // the last/smallest option, textWidth stays as its (still too
        // wide) measurement and the name gets clipped as a last resort.
    }

    display->setFont(chosenFont);
    int16_t maxX = OLED_MENU_WIDTH - textWidth;
    int16_t maxY = OLED_MENU_HEIGHT - chosenHeight;
    int16_t x = maxX > 0 ? rand() % maxX : 0;
    int16_t y = maxY > 0 ? rand() % maxY : 0;
    display->drawString(x, y, name);
    return true;
}

// Respects "Visor OLED: Exibicao" (uopt->oledPresetDisplayMode): shows the
// preset's icon animation or its name, matching whichever the idle screen
// (currentSettingHandler) is also showing. Falls back to the default
// bouncing-text screensaver (returns false) when there's no custom preset
// active, or the icon has no animation yet.
bool presetScreenSaverHandler(OLEDDisplay *display)
{
    if (uopt->oledPresetDisplayMode == 1) {
        return presetIconScreenSaver(display);
    }
    return presetNameScreenSaver(display);
}
#if ENABLE_WIFI
bool wifiMenuHandler(OLEDMenuManager *manager, OLEDMenuItem *item, OLEDMenuNav, bool)
{
    static char ssid[64];
    static char ip[25];
    static char domain[25];
    WiFiMode_t wifiMode = WiFi.getMode();
    manager->clearSubItems(item);
    if (wifiMode == WIFI_STA) {
        snprintf(ssid, sizeof(ssid), "SSID: %s", WiFi.SSID().c_str());
        manager->registerItem(item, 0, ssid);
        if (WiFi.isConnected()) {
            manager->registerItem(item, 0, IMAGE_ITEM(TEXT_WIFI_CONNECTED));
            manager->registerItem(item, 0, IMAGE_ITEM(TEXT_WIFI_URL));
            snprintf(ip, sizeof(ip), "http://%s", WiFi.localIP().toString().c_str());
            manager->registerItem(item, 0, ip);
            snprintf(domain, sizeof(domain), "http://%s", device_hostname_full);
            manager->registerItem(item, 0, domain);
        } else {
            // shouldn't happen?
            manager->registerItem(item, 0, IMAGE_ITEM(TEXT_WIFI_DISCONNECTED));
        }
    } else if (wifiMode == WIFI_AP) {
        manager->registerItem(item, 0, IMAGE_ITEM(TEXT_WIFI_CONNECT_TO));
        snprintf(ssid, sizeof(ssid), "SSID: %s (%s)", ap_ssid, ap_password);
        manager->registerItem(item, 0, ssid);
        manager->registerItem(item, 0, IMAGE_ITEM(TEXT_WIFI_URL));
        manager->registerItem(item, 0, "http://192.168.4.1");
        snprintf(domain, sizeof(domain), "http://%s", device_hostname_full);
        manager->registerItem(item, 0, domain);
    } else {
        // shouldn't happen?
        manager->registerItem(item, 0, IMAGE_ITEM(TEXT_WIFI_DISCONNECTED));
    }
    return true;
}
#endif
bool osdMenuHanlder(OLEDMenuManager *manager, OLEDMenuItem *, OLEDMenuNav nav, bool isFirstTime)
{
    static unsigned long start;
    static long left;
    char buf[30];
    auto display = manager->getDisplay();

    if (isFirstTime) {
        left = OSD_TIMEOUT;
        start = millis();
        manager->freeze();
        osdManager.tick(OSDNav::ENTER);
    } else {
        display->clear();
        display->setColor(OLEDDISPLAY_COLOR::WHITE);
        display->setFont(ArialMT_Plain_16);
        display->setTextAlignment(OLEDDISPLAY_TEXT_ALIGNMENT::TEXT_ALIGN_CENTER);
        display->drawStringf(OLED_MENU_WIDTH / 2, 16, buf, "OSD (%ds)", left / 1000 + 1);
        display->display();
        if (REVERSE_ROTARY_ENCODER_FOR_OLED_MENU){
            // reverse nav back to normal
            if(nav == OLEDMenuNav::DOWN) {
                nav = OLEDMenuNav::UP;
            } else if(nav == OLEDMenuNav::UP) {
                nav = OLEDMenuNav::DOWN;
            }
        }
        switch (nav) {
            case OLEDMenuNav::ENTER:
                osdManager.tick(OSDNav::ENTER);
                start = millis();
                break;
            case OLEDMenuNav::DOWN:
                if(REVERSE_ROTARY_ENCODER_FOR_OSD) {
                    osdManager.tick(OSDNav::RIGHT);
                } else {
                    osdManager.tick(OSDNav::LEFT);
                }
                start = millis();
                break;
            case OLEDMenuNav::UP:
                if(REVERSE_ROTARY_ENCODER_FOR_OSD) {
                    osdManager.tick(OSDNav::LEFT);
                } else {
                    osdManager.tick(OSDNav::RIGHT);
                }
                start = millis();
                break;
            default:
                break;
        }
        left = OSD_TIMEOUT - (millis() - start);
        if (left <= 0) {
            manager->unfreeze();
            osdManager.menuOff();
        }
    }
    return true;
}
void initOLEDMenu()
{
    OLEDMenuItem *root = oledMenu.rootItem;
    oledMenu.screenSaverHandler = presetScreenSaverHandler;

    // OSD Menu
    oledMenu.registerItem(root, MT_NULL, IMAGE_ITEM(OM_OSD), osdMenuHanlder);

    // Resolutions
    OLEDMenuItem *resMenu = oledMenu.registerItem(root, MT_NULL, IMAGE_ITEM(OM_RESOLUTION));
    const char *resolutions[5] = {"1280x960", "1280x1024", "1280x720", "1920x1080", "480/576"};
    uint8_t tags[5] = {MT_1280x960, MT1280x1024, MT1280x720, MT1920x1080, MT_480s576};
    for (int i = 0; i < 5; ++i) {
        oledMenu.registerItem(resMenu, tags[i], resolutions[i], resolutionMenuHandler);
    }
    // downscale and passthrough
    oledMenu.registerItem(resMenu, MT_DOWNSCALE, IMAGE_ITEM(OM_DOWNSCALE), resolutionMenuHandler);
    oledMenu.registerItem(resMenu, MT_BYPASS, IMAGE_ITEM(OM_PASSTHROUGH), resolutionMenuHandler);

    // Presets
    oledMenu.registerItem(root, MT_NULL, IMAGE_ITEM(OM_PRESET), presetsCreationMenuHandler);

    // WiFi
#if ENABLE_WIFI
    oledMenu.registerItem(root, MT_NULL, IMAGE_ITEM(OM_WIFI), wifiMenuHandler);
#endif

    // Current Settings
    oledMenu.registerItem(root, MT_NULL, IMAGE_ITEM(OM_CURRENT), currentSettingHandler);

    // Reset (Misc.)
    OLEDMenuItem *resetMenu = oledMenu.registerItem(root, MT_NULL, IMAGE_ITEM(OM_RESET_RESTORE));
    oledMenu.registerItem(resetMenu, MT_RESET_GBS, IMAGE_ITEM(OM_RESET_GBS), resetMenuHandler);
    oledMenu.registerItem(resetMenu, MT_RESTORE_FACTORY, IMAGE_ITEM(OM_RESTORE_FACTORY), resetMenuHandler);
#if ENABLE_WIFI
    oledMenu.registerItem(resetMenu, MT_RESET_WIFI, IMAGE_ITEM(OM_RESET_WIFI), resetMenuHandler);
#endif
}
