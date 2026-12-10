/*
 * Lanceur de l'icone « Rexo Studio » du Bureau (Contents/MacOS/RexoStudio).
 *
 * Pourquoi un programme compile et pas un script : macOS protege le Bureau, les
 * Telechargements, les Documents et les cartes memoire (TCC). Il demande
 * l'autorisation a l'application « responsable » du processus qui lit ces dossiers.
 * Un script bash n'a pas d'identite : macOS refuse sans rien demander, et Rexo ne
 * voit aucun fichier a importer. Ce lanceur, signe avec l'identifiant de
 * l'application, reste le parent de Rexo Studio : macOS affiche « Rexo Studio
 * souhaite acceder... » une seule fois et retient la reponse.
 *
 * Contents/Resources/projet : 1re ligne = dossier de Rexo Studio, 2e = port.
 * Rexo deja lance -> ouvre seulement la page. Sinon lance start.sh, attend le
 * serveur, ouvre la page, puis attend la fin de Rexo (bouton Quitter).
 */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <netinet/in.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static int server_up(int port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return 0;
    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_port = htons((unsigned short)port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int ok = connect(fd, (struct sockaddr *)&addr, sizeof addr) == 0;
    close(fd);
    return ok;
}

static void run_wait(char *const argv[]) {
    pid_t pid;
    if (posix_spawn(&pid, argv[0], NULL, NULL, argv, environ) == 0) waitpid(pid, NULL, 0);
}

static void alert(const char *title, const char *message) {
    /* Texte passe en arguments, jamais dans le script AppleScript */
    char *argv[] = {"/usr/bin/osascript", "-e", "on run argv",
                    "-e", "display alert (item 1 of argv) message (item 2 of argv) as critical",
                    "-e", "end run", (char *)title, (char *)message, NULL};
    run_wait(argv);
}

static void open_page(int port) {
    char url[64];
    snprintf(url, sizeof url, "http://127.0.0.1:%d", port);
    char *argv[] = {"/usr/bin/open", url, NULL};
    run_wait(argv);
}

int main(void) {
    char exe[PATH_MAX], real[PATH_MAX], conf[PATH_MAX], project[PATH_MAX] = "";
    uint32_t size = sizeof exe;
    int port = 8080;
    if (_NSGetExecutablePath(exe, &size) != 0 || !realpath(exe, real)) return 1;
    char *slash = strrchr(real, '/');                 /* .../Contents/MacOS/RexoStudio */
    if (!slash) return 1;
    *slash = '\0';
    snprintf(conf, sizeof conf, "%s/../Resources/projet", real);
    FILE *fh = fopen(conf, "r");
    if (fh) {
        if (fgets(project, sizeof project, fh)) project[strcspn(project, "\r\n")] = '\0';
        if (fscanf(fh, "%d", &port) != 1) port = 8080;
        fclose(fh);
    }

    if (server_up(port)) {
        open_page(port);
        return 0;
    }
    char start[PATH_MAX];
    snprintf(start, sizeof start, "%s/start.sh", project);
    if (!project[0] || access(start, X_OK) != 0) {
        alert("Rexo Studio est introuvable", project[0] ? project : conf);
        return 1;
    }

    const char *home = getenv("HOME");
    char logdir[PATH_MAX], logfile[PATH_MAX];
    snprintf(logdir, sizeof logdir, "%s/Library/Logs", home ? home : "/tmp");
    snprintf(logfile, sizeof logfile, "%s/RexoStudio.log", logdir);
    mkdir(logdir, 0755);

    setenv("MONTAGIA_NO_BROWSER", "1", 1);
    setenv("PATH", "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", 1);
    if (chdir(project) != 0) {
        alert("Rexo Studio est introuvable", project);
        return 1;
    }
    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, "/dev/null", O_RDONLY, 0);
    posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, logfile, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    posix_spawn_file_actions_adddup2(&actions, STDOUT_FILENO, STDERR_FILENO);
    char *argv[] = {"/bin/bash", "./start.sh", NULL};
    pid_t child;
    int err = posix_spawn(&child, argv[0], &actions, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    if (err != 0) {
        alert("Rexo Studio n'a pas démarré", strerror(err));
        return 1;
    }

    int status = 0;
    for (int i = 0; i < 90 && !server_up(port); i++) {
        if (waitpid(child, &status, WNOHANG) == child) {
            alert("Rexo Studio n'a pas démarré", logfile);
            return 1;
        }
        sleep(1);
    }
    if (!server_up(port)) {
        alert("Rexo Studio n'a pas démarré", logfile);
        return 1;
    }
    open_page(port);
    /* Reste le parent de Rexo : macOS lui attribue les acces aux dossiers proteges */
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
