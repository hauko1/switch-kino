// Kino – vlastní „Netflix“ pro Nintendo Switch: katalog filmů ze SD karty, přehrávání přes SwitchWave (záloha NXMP).
//
// SD karta:
//   sdmc:/filmy/filmy.tsv        katalog (vyrábí ho pc/kino_sd.py)
//   sdmc:/filmy/<soubor>         filmy
//   sdmc:/filmy/plakaty/<x>.jpg  plakáty
//   sdmc:/switch/SwitchWave/SwitchWave.nro  přehrávač s ovládáním (jen v plném režimu = hra s podrženým R)
//   sdmc:/switch/nxmp/nxmp.nro   záloha (z alba / když SwitchWave chybí), bez ovládání na obrazovce
//
// Ovládání: ←/→ (i páčka, držením rychle) = výběr, A = přehrát, X = podrobnosti, B = zpět,
//           + = zpět do Homebrew Menu. Po filmu se upravený SwitchWave vrací do Kina.
//
// Na PC jde sestavit náhled (pc/nahled.sh): -DNAHLED, cesty se přesměrují do složek na disku.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#ifdef __SWITCH__
#include <switch.h>
#endif
#include <SDL2/SDL.h>
#include <SDL2/SDL_image.h>
#include <SDL2/SDL_ttf.h>

#ifndef SD
#define SD "sdmc:/"
#endif
#ifndef ROMFS
#define ROMFS "romfs:/"
#endif

#define W 1280
#define H 720
#define MAXF 400
#define KATALOG    SD "filmy/filmy.tsv"
#define SWITCHWAVE SD "switch/SwitchWave/SwitchWave.nro"
#define NXMP       SD "switch/nxmp/nxmp.nro"

// tlačítka v SDL2 portu pro Switch
enum { JOY_A = 0, JOY_B = 1, JOY_X = 2, JOY_Y = 3, JOY_PLUS = 10, JOY_MINUS = 11,
       JOY_LEFT = 12, JOY_UP = 13, JOY_RIGHT = 14, JOY_DOWN = 15,
       JOY_LSTICK_LEFT = 16, JOY_LSTICK_UP = 17, JOY_LSTICK_RIGHT = 18, JOY_LSTICK_DOWN = 19 };

typedef struct {
    char nazev[160], rok[8], soubor[256], plakat[256], popis[1400], zanr[96];
    int minut;
    SDL_Texture *tex, *rozmazany;   // plakát a jeho rozmazaná verze na pozadí
    int tex_zkouseno;
} Film;

static Film filmy[MAXF];
static int pocet = 0, vyber = 0, detail = 0, konec = 0;
static char hlaska[256] = "";
static SDL_Renderer *r;
static TTF_Font *f_logo, *f_titul, *f_titul2, *f_tucny, *f_text, *f_maly, *f_tlac, *f_plakat;
static SDL_Texture *t_kruh, *t_prechod;   // vyhlazený kruh (rohy, ikony), průhledný přechod

// barvy
static const SDL_Color BILA = {255, 255, 255, 255}, SEDA = {178, 178, 178, 255}, SVETLA = {225, 225, 225, 255},
                       CERNA = {12, 12, 12, 255}, CERVENA = {229, 9, 20, 255}, ZELENA = {70, 211, 105, 255};

// rozměry řady plakátů
static const int PW = 124, PH = 186, MEZERA = 18, RADA_Y = 440, OKRAJ = 56;
static float posun = 0, posun_cil = 0;   // vodorovné posunutí řady (plynulá animace)
static float zvyr = 0;                   // animovaná poloha zvýraznění
static float prolinani = 1;              // prolínání pozadí při změně filmu
static int predchozi = -1;
static Uint32 cas_zmeny = 0;

// ---------------------------------------------------------------- platforma

static int plny_rezim(void) {
#ifdef __SWITCH__
    // SwitchWave potřebuje plný režim aplikace (hra s podrženým R); z alba ukáže jen černou obrazovku.
    AppletType t = appletGetAppletType();
    return t == AppletType_Application || t == AppletType_SystemApplication;
#else
    return 1;
#endif
}

static int muze_spustit(void) {
#ifdef __SWITCH__
    return envHasNextLoad();
#else
    return 1;
#endif
}

static void spust(const char *nro, const char *argv) {
#ifdef __SWITCH__
    envSetNextLoad(nro, argv);
#else
    printf("[náhled] spustil bych: %s\n", argv); (void)nro;
#endif
}

static int existuje(const char *cesta) {
    FILE *t = fopen(cesta, "rb");
    if (t) fclose(t);
    return t != NULL;
}

// ---------------------------------------------------------------- katalog

static void pole(char *cil, size_t n, const char *z) { snprintf(cil, n, "%s", z ? z : ""); }

static void nacti_katalog(void) {
    FILE *fp = fopen(KATALOG, "r");
    if (!fp) { snprintf(hlaska, sizeof hlaska, "Na SD kartě chybí filmy/filmy.tsv. Nahraj filmy nástrojem kino_sd.py."); return; }
    static char radek[4096];
    int prvni = 1;
    while (pocet < MAXF && fgets(radek, sizeof radek, fp)) {
        radek[strcspn(radek, "\r\n")] = 0;
        if (prvni) { prvni = 0; if (strncmp(radek, "nazev\t", 6) == 0) continue; }  // hlavička
        char *p[8] = {0}; int i = 0; char *s = radek;
        p[i++] = s;
        while (*s && i < 8) { if (*s == '\t') { *s = 0; p[i++] = s + 1; } s++; }
        if (i < 4) continue;
        Film *f = &filmy[pocet];
        memset(f, 0, sizeof *f);
        pole(f->nazev, sizeof f->nazev, p[0]);
        pole(f->rok, sizeof f->rok, p[1]);
        pole(f->soubor, sizeof f->soubor, p[2]);
        pole(f->plakat, sizeof f->plakat, p[3]);
        f->minut = p[4] ? atoi(p[4]) : 0;
        pole(f->zanr, sizeof f->zanr, p[5]);
        pole(f->popis, sizeof f->popis, p[6]);
        pocet++;
    }
    fclose(fp);
    if (pocet == 0) snprintf(hlaska, sizeof hlaska, "Katalog je prázdný. Nahraj filmy nástrojem kino_sd.py.");
}

// plakát + jeho rozmazaná kopie (zmenšit na 24×36 a zpět roztáhnout = levné rozmazání)
static void nacti_plakat(Film *f) {
    if (f->tex_zkouseno) return;
    f->tex_zkouseno = 1;
    if (!f->plakat[0]) return;
    char cesta[320];
    snprintf(cesta, sizeof cesta, SD "filmy/plakaty/%s", f->plakat);
    SDL_SetHint(SDL_HINT_RENDER_SCALE_QUALITY, "1");
    f->tex = IMG_LoadTexture(r, cesta);
    if (!f->tex) return;
    f->rozmazany = SDL_CreateTexture(r, SDL_PIXELFORMAT_RGBA8888, SDL_TEXTUREACCESS_TARGET, 24, 36);
    if (f->rozmazany) {
        SDL_Texture *stary = SDL_GetRenderTarget(r);
        SDL_SetRenderTarget(r, f->rozmazany);
        SDL_RenderCopy(r, f->tex, NULL, NULL);
        SDL_SetRenderTarget(r, stary);
    }
}

// ---------------------------------------------------------------- textury pomocníků

static void vytvor_pomocne(void) {
    // vyhlazený bílý kruh 128×128 (alfa podle vzdálenosti od středu)
    SDL_Surface *s = SDL_CreateRGBSurfaceWithFormat(0, 128, 128, 32, SDL_PIXELFORMAT_RGBA32);
    Uint32 *px = s->pixels;
    for (int y = 0; y < 128; y++)
        for (int x = 0; x < 128; x++) {
            float d = sqrtf((x - 63.5f) * (x - 63.5f) + (y - 63.5f) * (y - 63.5f));
            float a = 64.0f - d; a = a < 0 ? 0 : a > 1 ? 1 : a;
            px[y * 128 + x] = SDL_MapRGBA(s->format, 255, 255, 255, (Uint8)(a * 255));
        }
    t_kruh = SDL_CreateTextureFromSurface(r, s);
    SDL_FreeSurface(s);
    // přechod 256×1: alfa 255 → 0 (zleva doprava)
    s = SDL_CreateRGBSurfaceWithFormat(0, 256, 1, 32, SDL_PIXELFORMAT_RGBA32);
    px = s->pixels;
    for (int x = 0; x < 256; x++) {
        float t = x / 255.0f;
        px[x] = SDL_MapRGBA(s->format, 255, 255, 255, (Uint8)(255 * (1 - t * t * (3 - 2 * t))));
    }
    t_prechod = SDL_CreateTextureFromSurface(r, s);
    SDL_FreeSurface(s);
    SDL_SetTextureBlendMode(t_kruh, SDL_BLENDMODE_BLEND);
    SDL_SetTextureBlendMode(t_prechod, SDL_BLENDMODE_BLEND);
}

// ---------------------------------------------------------------- kreslení

static void barva(SDL_Color c, int a) { SDL_SetRenderDrawColor(r, c.r, c.g, c.b, a); }
static void obdelnik(int x, int y, int w, int h) { SDL_Rect q = {x, y, w, h}; SDL_RenderFillRect(r, &q); }

static void kruh(int cx, int cy, int prumer, SDL_Color c, int a) {
    SDL_SetTextureColorMod(t_kruh, c.r, c.g, c.b);
    SDL_SetTextureAlphaMod(t_kruh, a);
    SDL_Rect d = {cx - prumer / 2, cy - prumer / 2, prumer, prumer};
    SDL_RenderCopy(r, t_kruh, NULL, &d);
}

// obdélník se zakulacenými rohy (poloměr rad)
static void zaobleny(int x, int y, int w, int h, int rad, SDL_Color c, int a) {
    if (rad * 2 > h) rad = h / 2;
    if (rad * 2 > w) rad = w / 2;
    SDL_SetTextureColorMod(t_kruh, c.r, c.g, c.b);
    SDL_SetTextureAlphaMod(t_kruh, a);
    int d = rad * 2;
    SDL_Rect src[4] = {{0, 0, 64, 64}, {64, 0, 64, 64}, {0, 64, 64, 64}, {64, 64, 64, 64}};
    SDL_Rect dst[4] = {{x, y, rad, rad}, {x + w - rad, y, rad, rad}, {x, y + h - rad, rad, rad}, {x + w - rad, y + h - rad, rad, rad}};
    for (int i = 0; i < 4; i++) SDL_RenderCopy(r, t_kruh, &src[i], &dst[i]);
    barva(c, a);
    obdelnik(x + rad, y, w - d, h);
    obdelnik(x, y + rad, rad, h - d);
    obdelnik(x + w - rad, y + rad, rad, h - d);
}

// přechod do černé: smer 0 = zleva (plná vlevo), 1 = zdola (plná dole), 2 = shora
static void prechod(int x, int y, int w, int h, int smer, int a) {
    SDL_SetTextureColorMod(t_prechod, 12, 12, 12);
    SDL_SetTextureAlphaMod(t_prechod, a);
    if (smer == 0) {
        SDL_Rect d = {x, y, w, h};
        SDL_RenderCopy(r, t_prechod, NULL, &d);
    } else {
        // otočený přechod: textura 256×1 otočená o 90° (střed otáčení = střed cíle)
        SDL_Rect d = {x + w / 2 - h / 2, y + h / 2 - w / 2, h, w};
        SDL_RenderCopyEx(r, t_prechod, NULL, &d, smer == 1 ? 270 : 90, NULL, SDL_FLIP_NONE);
    }
}

// --- text s mezipamětí (vykreslení textu je drahé, na obrazovce je pořád to samé)
typedef struct { TTF_Font *font; int wrap; SDL_Color c; char t[1400]; SDL_Texture *tx; int w, h; Uint32 pouzito; } TextCache;
#define NCACHE 48
static TextCache cache[NCACHE];

static TextCache *text_tex(TTF_Font *font, const char *t, SDL_Color c, int wrap) {
    Uint32 ted = SDL_GetTicks();
    int nejstarsi = 0;
    for (int i = 0; i < NCACHE; i++) {
        TextCache *k = &cache[i];
        if (k->tx && k->font == font && k->wrap == wrap && k->c.r == c.r && k->c.g == c.g && k->c.b == c.b &&
            strcmp(k->t, t) == 0) { k->pouzito = ted; return k; }
        if (cache[i].pouzito < cache[nejstarsi].pouzito) nejstarsi = i;
    }
    TextCache *k = &cache[nejstarsi];
    if (k->tx) SDL_DestroyTexture(k->tx);
    memset(k, 0, sizeof *k);
    SDL_Surface *s = wrap > 0 ? TTF_RenderUTF8_Blended_Wrapped(font, t, c, wrap) : TTF_RenderUTF8_Blended(font, t, c);
    if (!s) return NULL;
    k->tx = SDL_CreateTextureFromSurface(r, s);
    k->w = s->w; k->h = s->h;
    SDL_FreeSurface(s);
    k->font = font; k->wrap = wrap; k->c = c; k->pouzito = ted;
    snprintf(k->t, sizeof k->t, "%s", t);
    return k;
}

// vypíše text; wrap > 0 = zalamovat, max_h > 0 = oříznout výšku (na celé řádky). Vrací výšku.
static int text(TTF_Font *font, const char *t, int x, int y, SDL_Color c, int wrap, int max_h, int a) {
    if (!t || !*t) return 0;
    TextCache *k = text_tex(font, t, c, wrap);
    if (!k || !k->tx) return 0;
    int h = k->h;
    if (max_h > 0 && h > max_h) { int lh = TTF_FontLineSkip(font); h = (max_h / lh) * lh; }
    SDL_Rect src = {0, 0, k->w, h}, dst = {x, y, k->w, h};
    SDL_SetTextureAlphaMod(k->tx, a);
    SDL_RenderCopy(r, k->tx, &src, &dst);
    return h;
}

static int sirka(TTF_Font *font, const char *t) { int w = 0, h = 0; TTF_SizeUTF8(font, t, &w, &h); return w; }

// ikona tlačítka Switche: kruh s písmenem
static int ikona(const char *pismeno, int x, int cy, int prumer, SDL_Color pozadi, SDL_Color popredi) {
    kruh(x + prumer / 2, cy, prumer, pozadi, 255);
    int w = sirka(f_tlac, pismeno);
    text(f_tlac, pismeno, x + prumer / 2 - w / 2, cy - TTF_FontHeight(f_tlac) / 2, popredi, 0, 0, 255);
    return prumer;
}

// tlačítko ve stylu pilulky: [ikona] Text
static int pilulka(int x, int y, const char *pismeno, const char *popis, int bile) {
    int h = 52, tw = sirka(f_tucny, popis), w = 22 + 30 + 12 + tw + 26;
    SDL_Color pozadi = bile ? BILA : (SDL_Color){110, 110, 110, 255};
    zaobleny(x, y, w, h, 8, pozadi, bile ? 255 : 170);
    ikona(pismeno, x + 22, y + h / 2, 30, bile ? CERNA : BILA, bile ? BILA : CERNA);
    text(f_tucny, popis, x + 22 + 30 + 12, y + h / 2 - TTF_FontHeight(f_tucny) / 2, bile ? CERNA : BILA, 0, 0, 255);
    return w;
}

static void meta(Film *f, char *buf, size_t n) {
    char delka[32] = "";
    if (f->minut > 0) snprintf(delka, sizeof delka, "%d h %02d min", f->minut / 60, f->minut % 60);
    snprintf(buf, n, "%s%s%s", f->rok, (f->rok[0] && delka[0]) ? "  ·  " : "", delka);
}

// rozmazané pozadí přes celou obrazovku (výřez plakátu na šířku), s alfou
static void pozadi_filmu(Film *f, int a) {
    nacti_plakat(f);
    if (!f->rozmazany) return;
    SDL_SetTextureAlphaMod(f->rozmazany, a);
    SDL_Rect src = {0, 8, 24, 14};   // horní-střední pás plakátu, poměr ~16:9
    SDL_Rect dst = {0, 0, W, H};
    SDL_RenderCopy(r, f->rozmazany, &src, &dst);
}

static void kresli_plakat_st(Film *f, int x, int y, int w, int h, int a, int stin) {
    nacti_plakat(f);
    if (stin) zaobleny(x - 6, y - 2, w + 12, h + 14, 12, CERNA, a * 90 / 255);
    if (f->tex) {
        SDL_SetTextureAlphaMod(f->tex, a);
        SDL_Rect d = {x, y, w, h};
        SDL_RenderCopy(r, f->tex, NULL, &d);
    } else {
        // náhradní plakát: tmavý přechod, červený pruh, název uprostřed
        zaobleny(x, y, w, h, 6, (SDL_Color){52, 52, 62, 255}, a);
        SDL_SetTextureColorMod(t_prechod, 20, 20, 26); SDL_SetTextureAlphaMod(t_prechod, a);
        SDL_Rect d = {x + w / 2 - h / 2, y + h / 2 - w / 2, h, w};
        SDL_RenderCopyEx(r, t_prechod, NULL, &d, 270, NULL, SDL_FLIP_NONE);
        barva(CERVENA, a); obdelnik(x, y + h - 5, w, 5);
        TTF_Font *ff = w >= 180 ? f_tucny : f_plakat;
        TextCache *k = text_tex(ff, f->nazev, SVETLA, w - 20);
        if (k && k->tx) {
            int th = k->h > h - 30 ? h - 30 : k->h;
            text(ff, f->nazev, x + 10, y + (h - th) / 2, SVETLA, w - 20, h - 30, a);
        }
    }
}
static void kresli_plakat(Film *f, int x, int y, int w, int h, int a) { kresli_plakat_st(f, x, y, w, h, a, 1); }

static void kresli_napovedu(int v_detailu) {
    prechod(0, H - 90, W, 90, 1, 255);
    int x = OKRAJ, cy = H - 30;
    struct { const char *p, *t; } pol[] = {{"A", "Přehrát"}, {"X", "Podrobnosti"}, {"+", "Homebrew Menu"}};
    struct { const char *p, *t; } det[] = {{"A", "Přehrát"}, {"B", "Zpět"}};
    int n = v_detailu ? 2 : 3;
    for (int i = 0; i < n; i++) {
        const char *p = v_detailu ? det[i].p : pol[i].p, *t = v_detailu ? det[i].t : pol[i].t;
        if (!pocet && (i < 2) && !v_detailu) continue;
        x += ikona(p, x, cy, 28, SVETLA, CERNA) + 10;
        text(f_maly, t, x, cy - TTF_FontHeight(f_maly) / 2, SVETLA, 0, 0, 255);
        x += sirka(f_maly, t) + 34;
    }
    if (hlaska[0]) {
        int w = sirka(f_maly, hlaska);
        text(f_maly, hlaska, W - OKRAJ - w, cy - TTF_FontHeight(f_maly) / 2, (SDL_Color){255, 200, 90, 255}, 0, 0, 255);
    }
}

static void horni_lista(void) {
    prechod(0, 0, W, 110, 2, 200);
    text(f_logo, "KINO", OKRAJ, 16, CERVENA, 0, 0, 255);
    char pocty[64];
    snprintf(pocty, sizeof pocty, "%d %s", pocet, pocet == 1 ? "film" : (pocet >= 2 && pocet <= 4) ? "filmy" : "filmů");
    text(f_maly, pocty, OKRAJ + sirka(f_logo, "KINO") + 22, 34, SEDA, 0, 0, 255);
}

static void kresli_hlavni(void) {
    barva(CERNA, 255); SDL_RenderClear(r);

    if (pocet == 0) {
        horni_lista();
        text(f_titul, "Zatím tu nic není", OKRAJ, 240, BILA, 0, 0, 255);
        text(f_text, hlaska, OKRAJ, 320, SEDA, W - 2 * OKRAJ, 0, 255);
        kresli_napovedu(0);
        return;
    }

    // --- pozadí: rozmazaný plakát vybraného filmu, prolnutí s předchozím
    Film *f = &filmy[vyber];
    if (predchozi >= 0 && prolinani < 1) pozadi_filmu(&filmy[predchozi], 255);
    pozadi_filmu(f, (int)(255 * prolinani));
    barva(CERNA, 110); obdelnik(0, 0, W, H);           // ztmavení
    prechod(0, 0, 820, H, 0, 255);                      // tma zleva (čitelný text)
    prechod(0, RADA_Y - 150, W, H - RADA_Y + 150, 1, 255); // tma zdola (řada plakátů)

    horni_lista();

    // --- velký náhled (hero)
    int a = (int)(255 * (0.35f + 0.65f * prolinani));
    int pw = 196, ph = 294, px = W - OKRAJ - pw, py = 88;
    kresli_plakat(f, px, py, pw, ph, a);

    int tx = OKRAJ, ty = 92, tw = px - OKRAJ - 70;
    TTF_Font *ft = sirka(f_titul, f->nazev) > tw ? f_titul2 : f_titul;
    ty += text(ft, f->nazev, tx, ty, BILA, tw, TTF_FontLineSkip(ft) * 2, a) + 6;

    char m[64]; meta(f, m, sizeof m);
    int mx = tx;
    if (m[0]) { text(f_tucny, m, mx, ty, BILA, 0, 0, a); mx += sirka(f_tucny, m) + 16; }
    if (f->zanr[0]) { zaobleny(mx, ty + 2, sirka(f_maly, f->zanr) + 20, 28, 6, BILA, 40);
                      text(f_maly, f->zanr, mx + 10, ty + 3, SVETLA, 0, 0, a); }
    ty += 38;

    text(f_text, f->popis[0] ? f->popis : "Bez popisu.", tx, ty, SVETLA, tw - 40, TTF_FontLineSkip(f_text) * 3, a);

    int by = 316, bx = tx;
    bx += pilulka(bx, by, "A", "Přehrát", 1) + 14;
    pilulka(bx, by, "X", "Podrobnosti", 0);

    // --- řada plakátů
    text(f_tucny, "Moje filmy", OKRAJ, RADA_Y - 40, BILA, 0, 0, 255);
    float krok = PW + MEZERA;
    int viditelne = (W - 2 * OKRAJ) / (int)krok;
    if (vyber * krok - posun_cil > (viditelne - 2) * krok) posun_cil = vyber * krok - (viditelne - 2) * krok;
    if (vyber * krok - posun_cil < krok && vyber > 0) posun_cil = (vyber - 1) * krok;
    if (vyber == 0) posun_cil = 0;
    posun += (posun_cil - posun) * 0.22f;
    zvyr += (vyber - zvyr) * 0.3f;

    for (int i = 0; i < pocet; i++) {
        float x = OKRAJ + i * krok - posun;
        if (x < -PW * 1.3f || x > W) continue;
        float blizko = 1.0f - fabsf(i - zvyr); if (blizko < 0) blizko = 0;
        float s = 1.0f + 0.10f * blizko;
        int w = (int)(PW * s), h = (int)(PH * s);
        int xx = (int)(x - (w - PW) / 2), yy = RADA_Y - (h - PH) / 2;
        if (i != vyber) kresli_plakat(&filmy[i], xx, yy, w, h, 200);
    }
    {   // vybraný navrch, s rámečkem
        float x = OKRAJ + vyber * krok - posun;
        float s = 1.0f + 0.10f * (1.0f - fminf(1.0f, fabsf(vyber - zvyr)));
        int w = (int)(PW * s), h = (int)(PH * s);
        int xx = (int)(x - (w - PW) / 2), yy = RADA_Y - (h - PH) / 2;
        zaobleny(xx - 10, yy - 6, w + 20, h + 22, 14, CERNA, 110);   // stín
        zaobleny(xx - 4, yy - 4, w + 8, h + 8, 7, BILA, 255);          // bílý rámeček
        kresli_plakat_st(f, xx, yy, w, h, 255, 0);
    }

    kresli_napovedu(0);
}

static void kresli_detail(void) {
    Film *f = &filmy[vyber];
    barva(CERNA, 255); SDL_RenderClear(r);
    pozadi_filmu(f, 255);
    barva(CERNA, 150); obdelnik(0, 0, W, H);
    prechod(0, 0, W, H, 0, 200);

    int pw = 300, ph = 450, px = OKRAJ + 10, py = 96;
    kresli_plakat(f, px, py, pw, ph, 255);

    int x = px + pw + 60, y = 100, w = W - x - OKRAJ;
    TTF_Font *ft = sirka(f_titul, f->nazev) > w ? f_titul2 : f_titul;
    y += text(ft, f->nazev, x, y, BILA, w, TTF_FontLineSkip(ft) * 2, 255) + 8;
    char m[64]; meta(f, m, sizeof m);
    int mx = x;
    if (m[0]) { text(f_tucny, m, mx, y, BILA, 0, 0, 255); mx += sirka(f_tucny, m) + 16; }
    if (f->zanr[0]) { zaobleny(mx, y + 2, sirka(f_maly, f->zanr) + 20, 28, 6, BILA, 40);
                      text(f_maly, f->zanr, mx + 10, y + 3, SVETLA, 0, 0, 255); }
    y += 46;
    y += text(f_text, f->popis[0] ? f->popis : "Bez popisu.", x, y, SVETLA, w, H - 170 - y, 255) + 26;
    pilulka(x, H - 150, "A", "Přehrát", 1);

    text(f_logo, "KINO", OKRAJ, 16, CERVENA, 0, 0, 255);
    kresli_napovedu(1);
}

// ---------------------------------------------------------------- akce

static void prehraj(void) {
    Film *f = &filmy[vyber];
    if (!muze_spustit()) {
        snprintf(hlaska, sizeof hlaska, "Kino neběží z Homebrew Menu, film nejde předat přehrávači.");
        return;
    }
    // přehrávač bere jako argv[1] cestu k souboru; názvy na SD jsou bez mezer (kino_sd.py)
    static char argv[1600];
    if (plny_rezim() && existuje(SWITCHWAVE)) {   // SwitchWave: lišta, pauza, přetáčení, titulky, zvuk
        // argv[2] = název filmu pro horní lištu přehrávače, URL-kódovaný (argumenty dělí mezery)
        char nazev[600]; size_t n = 0;
        for (const unsigned char *c = (const unsigned char *)f->nazev; *c && n + 4 < sizeof nazev; c++) {
            if ((*c >= 'A' && *c <= 'Z') || (*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9') || *c == '-' || *c == '.')
                nazev[n++] = *c;
            else n += snprintf(nazev + n, sizeof nazev - n, "%%%02X", *c);
        }
        nazev[n] = 0;
        snprintf(argv, sizeof argv, "%s " SD "filmy/%s %s", SWITCHWAVE, f->soubor, nazev);
        spust(SWITCHWAVE, argv);
    } else if (existuje(NXMP)) {
        snprintf(argv, sizeof argv, "%s /filmy/%s", NXMP, f->soubor);
        spust(NXMP, argv);
    } else {
        snprintf(hlaska, sizeof hlaska, "Chybí přehrávač SwitchWave.");
        return;
    }
    konec = 1;
}


static void pohyb(int dx) {
    if (pocet == 0 || detail) return;
    int n = vyber + dx;
    if (n < 0) n = 0;
    if (n >= pocet) n = pocet - 1;
    if (n != vyber) {
        predchozi = vyber; vyber = n; prolinani = 0; cas_zmeny = SDL_GetTicks();
        hlaska[0] = 0;
    }
}

static void tlacitko(int b) {
    switch (b) {
        case JOY_PLUS: case JOY_MINUS: konec = 1; break;   // konec = návrat do Homebrew Menu
        case JOY_LEFT: case JOY_LSTICK_LEFT: case JOY_UP: case JOY_LSTICK_UP: pohyb(-1); break;
        case JOY_RIGHT: case JOY_LSTICK_RIGHT: case JOY_DOWN: case JOY_LSTICK_DOWN: pohyb(1); break;
        case JOY_A: if (pocet) prehraj(); break;
        case JOY_X: if (pocet) detail = !detail; break;
        case JOY_B: detail = 0; break;
    }
}

// ---------------------------------------------------------------- hlavní smyčka

static int bezi(void) {
#ifdef __SWITCH__
    return appletMainLoop();
#else
    return 1;
#endif
}

int main(int argc, char **argv) {
    (void)argc; (void)argv;
#ifdef __SWITCH__
    romfsInit();
#endif
    SDL_Init(SDL_INIT_VIDEO | SDL_INIT_JOYSTICK);
    IMG_Init(IMG_INIT_JPG | IMG_INIT_PNG);
    TTF_Init();
    SDL_Window *okno = SDL_CreateWindow("Kino", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED, W, H, SDL_WINDOW_SHOWN);
    r = SDL_CreateRenderer(okno, -1, SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC | SDL_RENDERER_TARGETTEXTURE);
    if (!r) r = SDL_CreateRenderer(okno, -1, SDL_RENDERER_SOFTWARE | SDL_RENDERER_TARGETTEXTURE);
    SDL_SetRenderDrawBlendMode(r, SDL_BLENDMODE_BLEND);
    SDL_SetHint(SDL_HINT_RENDER_SCALE_QUALITY, "1");
    SDL_JoystickOpen(0);

    f_logo   = TTF_OpenFont(ROMFS "fonty/NotoSans-Bold.ttf", 38);
    f_titul  = TTF_OpenFont(ROMFS "fonty/NotoSans-Bold.ttf", 52);
    f_titul2 = TTF_OpenFont(ROMFS "fonty/NotoSans-Bold.ttf", 40);
    f_tucny  = TTF_OpenFont(ROMFS "fonty/NotoSans-Bold.ttf", 22);
    f_tlac   = TTF_OpenFont(ROMFS "fonty/NotoSans-Bold.ttf", 17);
    f_plakat = TTF_OpenFont(ROMFS "fonty/NotoSans-Bold.ttf", 18);
    f_text   = TTF_OpenFont(ROMFS "fonty/NotoSans-Regular.ttf", 22);
    f_maly   = TTF_OpenFont(ROMFS "fonty/NotoSans-Regular.ttf", 19);
    vytvor_pomocne();

    nacti_katalog();
    if (pocet && !plny_rezim())
        snprintf(hlaska, sizeof hlaska, "Z alba hraje film bez ovládání – s ovládáním: hra s podrženým R.");

    // držení šipky / páčky = opakovaný posun
    int drzeno = -1; Uint32 drzeno_od = 0, posledni_opak = 0;

#ifdef NAHLED
    int snimek = 0;
    const char *scenar = getenv("KINO_SCENAR");   // např. "30:shot1,35:R,60:shot2,62:X,90:shot3"
#endif

    while (!konec && bezi()) {
        SDL_Event e;
        while (SDL_PollEvent(&e)) {
            if (e.type == SDL_QUIT) konec = 1;
            if (e.type == SDL_JOYBUTTONDOWN) {
                tlacitko(e.jbutton.button);
                int b = e.jbutton.button;
                if (b == JOY_LEFT || b == JOY_RIGHT || b == JOY_LSTICK_LEFT || b == JOY_LSTICK_RIGHT ||
                    b == JOY_UP || b == JOY_DOWN || b == JOY_LSTICK_UP || b == JOY_LSTICK_DOWN) {
                    drzeno = b; drzeno_od = posledni_opak = SDL_GetTicks();
                }
            }
            if (e.type == SDL_JOYBUTTONUP && e.jbutton.button == drzeno) drzeno = -1;
#ifdef NAHLED
            if (e.type == SDL_KEYDOWN) {
                SDL_Keycode k = e.key.keysym.sym;
                tlacitko(k == SDLK_LEFT ? JOY_LEFT : k == SDLK_RIGHT ? JOY_RIGHT : k == SDLK_RETURN ? JOY_A :
                         k == SDLK_x ? JOY_X : k == SDLK_b ? JOY_B : k == SDLK_ESCAPE ? JOY_PLUS : -1);
            }
#endif
        }
        Uint32 ted = SDL_GetTicks();
        if (drzeno >= 0 && ted - drzeno_od > 400 && ted - posledni_opak > 110) {
            tlacitko(drzeno); posledni_opak = ted;
        }
        if (prolinani < 1) { prolinani = (ted - cas_zmeny) / 260.0f; if (prolinani > 1) prolinani = 1; }

        if (detail) kresli_detail(); else kresli_hlavni();

#ifdef NAHLED
        snimek++;
        if (scenar) {
            char buf[512]; snprintf(buf, sizeof buf, "%s", scenar);
            for (char *tok = strtok(buf, ","); tok; tok = strtok(NULL, ",")) {
                int fr = atoi(tok); char *co = strchr(tok, ':');
                if (fr != snimek || !co) continue;
                co++;
                if (strncmp(co, "shot", 4) == 0) {
                    SDL_Surface *s = SDL_CreateRGBSurfaceWithFormat(0, W, H, 32, SDL_PIXELFORMAT_ARGB8888);
                    SDL_RenderReadPixels(r, NULL, SDL_PIXELFORMAT_ARGB8888, s->pixels, s->pitch);
                    char jm[64]; snprintf(jm, sizeof jm, "%s.bmp", co); SDL_SaveBMP(s, jm); SDL_FreeSurface(s);
                } else if (*co == 'R') tlacitko(JOY_RIGHT);
                else if (*co == 'L') tlacitko(JOY_LEFT);
                else if (*co == 'X') tlacitko(JOY_X);
                else if (*co == 'B') tlacitko(JOY_B);
                else if (*co == 'Q') konec = 1;
            }
        }
#endif
        SDL_RenderPresent(r);
#ifdef NAHLED
        SDL_Delay(16);
#endif
    }

    for (int i = 0; i < pocet; i++) {
        if (filmy[i].tex) SDL_DestroyTexture(filmy[i].tex);
        if (filmy[i].rozmazany) SDL_DestroyTexture(filmy[i].rozmazany);
    }
    for (int i = 0; i < NCACHE; i++) if (cache[i].tx) SDL_DestroyTexture(cache[i].tx);
    SDL_DestroyTexture(t_kruh); SDL_DestroyTexture(t_prechod);
    // Písma drží otevřené soubory z romfs:/ – musí se zavřít PŘED romfsExit(), jinak exit()
    // při zavírání zbylých FILE sáhne na odpojené zařízení a Kino spadne (2168-0002, _lseek_r).
    TTF_Font *pisma[] = {f_logo, f_titul, f_titul2, f_tucny, f_tlac, f_text, f_maly, f_plakat};
    for (int i = 0; i < 8; i++) if (pisma[i]) TTF_CloseFont(pisma[i]);
    TTF_Quit(); IMG_Quit();
    SDL_DestroyRenderer(r); SDL_DestroyWindow(okno);
    SDL_Quit();
#ifdef __SWITCH__
    romfsExit();
#endif
    return 0;
}
