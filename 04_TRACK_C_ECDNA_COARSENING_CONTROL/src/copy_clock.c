/* Individual-cell clock for the copy arms. NumPy owns each addressed PCG64
 * and supplies its distribution functions. No trajectory pooling or copy cap. */
#include <numpy/random/distributions.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>

const char *clock_sha(void) { return GNT_SOURCE_SHA; }

enum { EXACT, MENDELIAN, BINOMIAL, BETA, ZERO_FREE, EXTREME, UNCOUPLED };
enum { CONSTANT, PERIODIC, THRESHOLD, FORCED };

/* All integer quantities stay integral. The foreign caller checks the layout. */
typedef struct {
    int64_t n, copies, maximum, observation, requested, spend;
    int64_t deaths, applicants, divisions, removed, duplicated, residual, flux;
    double action;
} Tick;

size_t clock_tick_size(void) { return sizeof(Tick); }

static double decide(const double *policy, int t, int64_t y, double last, int consecutive) {
    switch ((int)policy[0]) {
    case CONSTANT: return policy[1];
    case PERIODIC: return t % (int)(policy[1] + policy[2]) < policy[1];
    case FORCED: if (consecutive >= policy[3]) return 0.; /* m == delta_obs */
    /* fall through */
    case THRESHOLD:
        if (y <= policy[2]) return 0.;
        if (t == 0 || y >= policy[1]) return 1.;
        return last;
    default: return NAN;
    }
}

static int64_t split_jump(bitgen_t *gen, int kernel, int64_t k,
                          int64_t mutation_num, int64_t mutation_den) {
    uint64_t step, numerator, denominator;
    if (kernel == MENDELIAN) {
        step = 1;
        numerator = mutation_num;
        denominator = mutation_den;
    } else if (kernel == ZERO_FREE) {
        uint64_t half = ((uint64_t)k + 1) / 2;
        step = (uint64_t)sqrt((double)half);
        if (step*step < half) ++step;
        numerator = k;
        denominator = 4 * step * step;
    } else {
        step = k;
        numerator = 1;
        denominator = 4 * (uint64_t)k;
    }
    uint64_t ticket = random_bounded_uint64(gen, 0, denominator-1, 0, false);
    return ticket < numerator ? -(int64_t)step :
           ticket < 2*numerator ? (int64_t)step : 0;
}

/* Specialized to the verified fixed-initial-state, two-period observation
 * design. Maintenance is at least one unit per cell and replication costs
 * at least one unit. Thus n never exceeds max(N0, floor(B/c0)). */
int copy_clock(bitgen_t *gen, const int64_t *prices, const double *params,
               const double *policy, int kernel, Tick *book) {
    const int64_t B = prices[0], base = prices[1], ck = prices[2];
    const int64_t rep = prices[3], dup = prices[4], num = prices[5], den = prices[6];
    const double p0 = params[0], d0 = params[1], max_kill = params[2];
    const double starve = params[3], gamma = params[4], alpha = params[5];
    int64_t cells[580], survivors[580], next[580], a[580], b[580];
    double beta[580];
    int applicants[580], mothers[580], funded[580];
    binomial_t cache = {0};
    if (kernel < EXACT || kernel > UNCOUPLED || prices[7] != 280
        || prices[8] < 0 || prices[8] > prices[7] || base <= 0 || rep < base
        || B/base != 580 || ck < 0 || dup < 0 || num < 0 || den <= 0 || num > den/2)
        return 8;
    int n = (int)prices[7], on = 0;
    for (int i = 0; i < n; ++i) cells[i] = i < n - prices[8] ? 0 : 6;
    double action = 0.;
    for (int t = 0; t <= 60; ++t) {
        Tick *row = book+t;
        *row = (Tick){0};
        int64_t total = 0, maximum = -1;
        for (int i = 0; i < n; ++i) {
            if (cells[i] < 0 || cells[i] > INT64_MAX - total) return 1;
            total += cells[i];
            if (cells[i] > maximum) maximum = cells[i];
        }
        row->n = n;
        row->copies = total;
        row->maximum = maximum;
        if (t) {
            const Tick *prev = row-1;
            if (n != prev->n-prev->deaths+prev->divisions
                || total-(prev->copies-prev->removed) != prev->duplicated+prev->residual)
                return 9;
            if (kernel != UNCOUPLED && (prev->flux || total-prev->copies > prev->copies))
                return 10;
        }
        if (t == 60) break;
        if (t % 2 == 0) {
            double y = nearbyint(n + random_normal(gen, 0., fmax(2., .03*n)));
            row->observation = y > 0 ? (int64_t)y : 0;
            action = decide(policy, t, row->observation, action, on);
        }
        if (!(action >= 0 && action <= 1)) return 2;
        row->action = action;
        on = action > 0 ? on+1 : 0;
        if (ck && total > (INT64_MAX-base*n)/ck) return 3;
        int64_t requested = base*n + ck*total;
        int64_t paid = requested < B ? requested : B;
        row->requested = requested;
        double phi = requested ? (double)paid / requested : 1.;
        double keep = (1-d0)*(1-starve*(1-phi));
        int alive = 0, demand = 0, divisions = 0;
        for (int i = 0; i < n; ++i) {
            double z = cells[i]/2.;
            double survival = keep * (1 - max_kill * action / (1 + z*z*z));
            if (gen->next_double(gen->state) < survival)
                survivors[alive++] = cells[i];
            else row->removed += cells[i];
        }
        for (int i = 0; i < alive; ++i) {
            funded[i] = 0;
            if (gen->next_double(gen->state) < p0/(1+gamma*survivors[i]))
                applicants[demand++] = i;
        }
        /* One Fisher-Yates permutation, then skip unaffordable applications. */
        for (int i = demand-1; i > 0; --i) {
            int j = (int)random_interval(gen, i);
            int tmp = applicants[j];
            applicants[j] = applicants[i];
            applicants[i] = tmp;
        }
        int64_t balance = B - paid;
        for (int j = 0; j < demand; ++j) {
            int i = applicants[j];
            if (balance < rep || (dup && survivors[i] > (balance-rep)/dup)) continue;
            balance -= rep + dup*survivors[i];
            funded[i] = 1;
            mothers[divisions++] = i;
            row->duplicated += survivors[i];
        }
        row->deaths = n-alive;
        row->applicants = demand;
        row->divisions = divisions;
        row->spend = B-paid-balance;
        if (balance < 0 || paid+row->spend+balance != B || alive+divisions > 580) return 4;
        /* Preserve the order of vector calls in kernels.sample. Zero-copy
         * mothers draw nothing. K2 draws all beta variates before binomials. */
        if (kernel == BETA) {
            for (int j = 0; j < divisions; ++j)
                if (survivors[mothers[j]]) beta[j] = random_beta(gen, alpha, alpha);
        }
        for (int j = 0; j < divisions; ++j) {
            int64_t k = survivors[mothers[j]];
            if (k > INT64_MAX/2) return 5;
            if (k == 0 || kernel == EXACT) a[j] = k;
            else if (kernel == BINOMIAL || kernel == BETA || kernel == UNCOUPLED)
                a[j] = random_binomial(gen, kernel == BETA ? beta[j] : .5, 2*k, &cache);
            else a[j] = k + split_jump(gen, kernel, k, num, den);
            b[j] = 2*k-a[j];
        }
        if (kernel == UNCOUPLED) {
            for (int j = 0; j < divisions; ++j) {
                int64_t k = survivors[mothers[j]];
                if (k) b[j] = random_binomial(gen, .5, 2*k, &cache);
                int64_t diff = b[j]-(2*k-a[j]);
                if (llabs(diff) > INT64_MAX-row->flux) return 6;
                row->residual += diff;
                row->flux += llabs(diff);
            }
        }
        int next_n = 0;
        for (int i = 0; i < alive; ++i)
            if (!funded[i]) next[next_n++] = survivors[i];
        for (int j = 0; j < divisions; ++j) next[next_n++] = a[j];
        for (int j = 0; j < divisions; ++j) next[next_n++] = b[j];
        if (next_n != alive+divisions) return 7;
        n = next_n;
        for (int i = 0; i < n; ++i) cells[i] = next[i];
    }
    return 0;
}
