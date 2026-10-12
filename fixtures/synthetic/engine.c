/* Synthetic I/O fixture, not a reference solution or a scoring gold standard. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

static int rows = 0, ready = 0;
static char model_bytes[4096];

static int read_table(const char *path) {
    FILE *f = fopen(path, "r");
    rows = 0;
    if (!f) { puts("ERROR input path unavailable"); return 1; }
    char buffer[512];
    if (!fgets(buffer, sizeof buffer, f)) {
        fclose(f); puts("ERROR empty input"); return 1;
    }
    while (fgets(buffer, sizeof buffer, f)) {
        double a,b,c,d,e,l;
        int n=sscanf(buffer,"%lf,%lf,%lf,%lf,%lf,%lf",&a,&b,&c,&d,&e,&l);
        if (n != 6) { fclose(f); puts("ERROR nonnumeric input"); rows=0; return 1; }
#ifndef BAD_VALIDATION
        if (!isfinite(a+b+c+d+e+l) || a<0 || b<0 || d<0 || d>1 || e<0 || e>1 || (l!=0 && l!=1)) {
            fclose(f); puts("ERROR invalid row"); rows=0; return 1;
        }
#endif
        ++rows;
    }
    fclose(f);
    if (!rows) { puts("ERROR empty input"); return 1; }
    printf("N=%d\n", rows);
    return 0;
}

static int open_weights(const char *path) {
    FILE *f = fopen(path,"r");
    if (!f) { puts("ERROR model unavailable"); return 1; }
    size_t n=fread(model_bytes,1,sizeof model_bytes-1,f);
    fclose(f);
    model_bytes[n]=0;
    ready=n>0;
    return !ready;
}

static int persist(const char *path) {
    if (!ready) { puts("ERROR model unavailable"); return 1; }
    FILE *f=fopen(path,"w");
    if (!f) { puts("ERROR cannot save"); return 1; }
    fputs(model_bytes,f);
    fclose(f);
    puts("SAVED");
    return 0;
}

static int predict(void) {
    if (!ready) { puts("ERROR model unavailable"); return 1; }
    puts("row,probability,label");
    for (int i=0;i<rows;++i) printf("%d,0.4,0\n",i+1);
    return 0;
}

int main(int argc,char **argv) {
#ifndef MENU_ONLY
    if (argc==3 && !strcmp(argv[1],"read")) return read_table(argv[2]);
    if (argc==4 && !strcmp(argv[1],"infer")) {
        if (open_weights(argv[2])) return 1;
        if (read_table(argv[3])) return 1;
        return predict();
    }
#endif
    char command[512],path[512];
    while (1) {
        printf("choice> "); fflush(stdout);
        if (!fgets(command,sizeof command,stdin)) break;
        if (command[0]=='X') break;
        if (command[0]=='R' || command[0]=='L' || command[0]=='S') {
            printf("path> "); fflush(stdout);
            if (!fgets(path,sizeof path,stdin)) break;
            path[strcspn(path,"\r\n")]=0;
        }
        if (command[0]=='R') read_table(path);
        if (command[0]=='L') open_weights(path);
        if (command[0]=='S') persist(path);
        if (command[0]=='P') predict();
    }
    return 0;
}
