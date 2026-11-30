/* memrank.c - each MPI rank holds (rank+1)*100 MB and keeps one core busy for SECONDS (default 90).
   Gives known per-task peaks so sacct's MaxRSS / MaxRSSTask / TRESUsageInTot can be checked. */
#include <mpi.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
    int rank, size; char host[256];
    MPI_Init(&argc, &argv);
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &size);
    double secs = argc > 1 ? atof(argv[1]) : 90;
    size_t mb = (size_t)(rank + 1) * 100;
    char *buf = malloc(mb << 20);
    memset(buf, 1, mb << 20);                 /* touch every page */
    int len; MPI_Get_processor_name(host, &len);
    printf("rank %d/%d on %s holds %zu MB\n", rank, size, host, mb); fflush(stdout);
    double t0 = MPI_Wtime(); volatile double x = 0;
    while (MPI_Wtime() - t0 < secs) x += 1;
    MPI_Barrier(MPI_COMM_WORLD);
    free(buf); MPI_Finalize(); return 0;
}
