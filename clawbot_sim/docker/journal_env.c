/*
 * journal_env.c — journalise toute ecriture dans l'environnement du processus.
 *
 * Objet : prouver qu'une variable est AJOUTEE (et non remplacee) pendant que le fil de
 * decouverte d'ignition-transport lit l'environnement avec getenv(). getenv() ne prend aucun
 * verrou ; setenv() peut reallouer le tableau `environ` et liberer l'ancien. Un lecteur
 * concurrent marche alors sur de la memoire liberee — c'est la pile du plantage de l'essai 60
 * (#0 getenv, #1 transport::env, #2-#5 Discovery, thread de reception).
 *
 * Ne fait aucune synchronisation : il observe, il ne corrige pas. Intercepter setenv avec un
 * mutex aurait masque le defaut au lieu de le montrer.
 *
 * Usage :
 *   gcc -shared -fPIC -O1 -o journal_env.so journal_env.c -ldl
 *   LD_PRELOAD=/chemin/journal_env.so CLE_JOURNAL=/tmp/journal-env.txt ign gazebo -s ...
 *
 * Sortie, une ligne par evenement, horodatee en millisecondes depuis le chargement :
 *   1234 tid=57 fils=3 setenv(SDF_PATH) existait=1 valeur="/opt/ros/humble/share"
 *   1235 tid=57 fils=3 pthread_create -> nouveau_tid=112
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>
#include <dirent.h>

static int (*vrai_setenv)(const char *, const char *, int);
static int (*vrai_putenv)(char *);
static int (*vrai_unsetenv)(const char *);
static int (*vrai_pthread_create)(void *, const void *, void *(*)(void *), void *);
static char *(*vrai_getenv)(const char *);

static int fd_journal = -1;
static struct timespec t0;
static __thread int dans_le_shim;

static long ms_depuis_chargement(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (t.tv_sec - t0.tv_sec) * 1000L + (t.tv_nsec - t0.tv_nsec) / 1000000L;
}

static int compter_fils(void)
{
    DIR *d = opendir("/proc/self/task");
    int n = 0;
    struct dirent *e;
    if (!d)
        return -1;
    while ((e = readdir(d)) != NULL)
        if (e->d_name[0] != '.')
            n++;
    closedir(d);
    return n;
}

/* Ecriture brute : pas de stdio, pas d'allocation, pas de variable d'environnement lue. */
static void ecrire(const char *ligne)
{
    if (fd_journal >= 0)
        (void)!write(fd_journal, ligne, strlen(ligne));
}

static void init(void)
{
    if (fd_journal >= 0)
        return;
    vrai_setenv = dlsym(RTLD_NEXT, "setenv");
    vrai_putenv = dlsym(RTLD_NEXT, "putenv");
    vrai_unsetenv = dlsym(RTLD_NEXT, "unsetenv");
    vrai_pthread_create = dlsym(RTLD_NEXT, "pthread_create");
    vrai_getenv = dlsym(RTLD_NEXT, "getenv");
    clock_gettime(CLOCK_MONOTONIC, &t0);
    const char *chemin = "/tmp/journal-env.txt";
    if (vrai_getenv) {
        const char *c = vrai_getenv("CLE_JOURNAL");
        if (c && *c)
            chemin = c;
    }
    fd_journal = open(chemin, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (fd_journal < 0)
        return;
    char l[192];
    snprintf(l, sizeof l, "%ld pid=%ld tid=%ld fils=%d demarrage\n",
             ms_depuis_chargement(), (long)getpid(), syscall(SYS_gettid), compter_fils());
    ecrire(l);
}

__attribute__((constructor)) static void au_chargement(void) { init(); }

static void tracer(const char *quoi, const char *nom, const char *valeur, int existait)
{
    char l[1024];
    int n = snprintf(l, sizeof l, "%ld pid=%ld tid=%ld fils=%d %s(%s) existait=%d",
                     ms_depuis_chargement(), (long)getpid(), syscall(SYS_gettid),
                     compter_fils(), quoi, nom ? nom : "?", existait);
    if (valeur && n > 0 && n < (int)sizeof(l) - 4)
        n += snprintf(l + n, sizeof(l) - n, " valeur=\"%.300s\"", valeur);
    if (n > 0 && n < (int)sizeof(l) - 1) {
        l[n++] = '\n';
        l[n] = '\0';
        ecrire(l);
    }
}

int setenv(const char *nom, const char *valeur, int ecraser)
{
    init();
    if (dans_le_shim)
        return vrai_setenv(nom, valeur, ecraser);
    dans_le_shim = 1;
    int existait = (nom && vrai_getenv && vrai_getenv(nom)) ? 1 : 0;
    tracer(existait ? "setenv-remplace" : "setenv-ajoute", nom, valeur, existait);
    dans_le_shim = 0;
    return vrai_setenv(nom, valeur, ecraser);
}

int putenv(char *chaine)
{
    init();
    if (dans_le_shim)
        return vrai_putenv(chaine);
    dans_le_shim = 1;
    char nom[256] = {0};
    size_t i = 0;
    if (chaine)
        while (chaine[i] && chaine[i] != '=' && i < sizeof(nom) - 1) {
            nom[i] = chaine[i];
            i++;
        }
    int existait = (nom[0] && vrai_getenv && vrai_getenv(nom)) ? 1 : 0;
    tracer(existait ? "putenv-remplace" : "putenv-ajoute", nom, chaine ? chaine + i + 1 : "", existait);
    dans_le_shim = 0;
    return vrai_putenv(chaine);
}

int unsetenv(const char *nom)
{
    init();
    if (dans_le_shim)
        return vrai_unsetenv(nom);
    dans_le_shim = 1;
    tracer("unsetenv", nom, NULL, 0);
    dans_le_shim = 0;
    return vrai_unsetenv(nom);
}

/* Sert a dater l'apparition des fils : le fil de reception de la decouverte est cree pendant
 * la construction de ServerPrivate, donc avant les setenv d'addResourcePaths(). */
int pthread_create(void *fil, const void *attr, void *(*debut)(void *), void *arg)
{
    init();
    if (dans_le_shim)
        return vrai_pthread_create(fil, attr, debut, arg);
    dans_le_shim = 1;
    char l[160];
    snprintf(l, sizeof l, "%ld pid=%ld tid=%ld fils=%d pthread_create (avant)\n",
             ms_depuis_chargement(), (long)getpid(), syscall(SYS_gettid), compter_fils());
    ecrire(l);
    dans_le_shim = 0;
    int r = vrai_pthread_create(fil, attr, debut, arg);
    return r;
}
