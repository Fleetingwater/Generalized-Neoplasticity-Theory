// Batch causal moment/EKF for the WC11 fixed-initial-law design. All requests, means and standard deviations
// are expressed in units of 12 RU throughout this update.
#include <stdint.h>
#include <string.h>
#include <math.h>

// These buffers hold at most three 400-row validation strata. The Python
// entry point checks the design and chunks larger panels before this call.
#ifndef GNT_SOURCE_SHA
#error "Supply the verified source digest"
#endif
const char *moment_sha(void) { return GNT_SOURCE_SHA; }

#ifdef __APPLE__
extern void vvexp(double *,const double *,const int *);
extern void vvlog(double *,const double *,const int *);
#else
static void vvexp(double *out,const double *in,const int *n) {
    for (int i=0; i<*n; ++i) out[i]=exp(in[i]);
}
static void vvlog(double *out,const double *in,const int *n) {
    for (int i=0; i<*n; ++i) out[i]=log(in[i]);
}
#endif

#define MX 1200
static inline double sq(double x){return x*x;}
// Each row is one trajectory. At observation ticks the score is emitted
// before conditioning on the current observation or reading its action.
// a = maintenance prices, baseline request rates, kill rates, R at zero,
//     two four-term switching blocks, two competition coefficients.
void batch(int n, const int32_t *restrict Y, const double *restrict U,
           const double *restrict a, double *restrict terms, double *restrict stats,int audit){
    if (n<=0 || n>MX) return;
    const double m1=a[0], m2=a[1], base1=a[2],base2=a[3], kill1=a[4],kill2=a[5];
    const double hs=a[15]/340.,hr=a[16]/340.;
    double s[MX],r[MX],v[MX]={0},w[MX]={0},c[MX]={0},fs[MX],logs[MX],dz[MX],ex[MX],pdf[MX],cdf[MX];
    double residual=0,bindings=0;
    for(int i=0;i<n;i++){s[i]=280-a[6];r[i]=a[6];}
    for(int t=0;t<=58;t++){
        if(!(t%2)){
            for(int i=0;i<n;i++){
                double total=s[i]+r[i];
                double h1=v[i]+c[i],h2=w[i]+c[i];
                double F=sq(fmax(2.,.03*total))+1./12+h1+h2;
                double err=Y[30*i+t/2]-total,inv=1./F;
                fs[i]=6.2831853071795864769*F;
                terms[(t/2)*n+i]=err*err*inv;
                s[i]=fmax(0.,s[i]+h1*inv*err);r[i]=fmax(0.,r[i]+h2*inv*err);
                v[i]-=h1*h1*inv;w[i]-=h2*h2*inv;c[i]-=h1*h2*inv;
            }
            vvlog(logs,fs,&n);
            for(int i=0;i<n;i++)terms[(t/2)*n+i]=.5*(logs[i]+terms[(t/2)*n+i]);
            if(t==58)break;
        }
        // A tick reads only the action already chosen at its start.
        for(int i=0;i<n;i++){
            double u=U[60*i+t],balance=580-m1*s[i]-m2*r[i];
            double fac=.485*(1.+580/fmax(580.,580-balance));
            double p=fac*(1-u*kill1)*(base1/(1+hs*r[i])),q=fac*(1-u*kill2)*(base2/(1+hr*s[i]));
            double ax=p*s[i],az=q*r[i],mu=m1*ax+m2*az;
            double sd=sqrt(fmax(0.,sq(m1)*ax*(1-p)+sq(m2)*az*(1-q)));
            double mean_price=ax+az>0?mu/(ax+az):1.;
            double limit=fmax(0.,balance/12-.5*mean_price);
            dz[i]=sd>0 ? (limit-mu)/sd : 0.;
            ex[i]=-.5*dz[i]*dz[i];
        }
        vvexp(pdf,ex,&n);
        for(int i=0;i<n;i++)cdf[i]=.5*erfc(-dz[i]*.7071067811865475244);
        for(int i=0;i<n;i++){
            const double u=U[60*i+t],m=m1*s[i]+m2*r[i],den=fmax(580.,m);
            const double phi=580./den,sv=.485*(1+phi),sg=m>580?-.485*phi/den:0;
            const double d=1-kill1*u,e=1-kill2*u,p1=sv*d,p2=sv*e;
            const double f1=1./(1+hs*r[i]),f2=1./(1+hr*s[i]);
            const double k1=base1*f1,k2=base2*f2;
            const double S=s[i]*p1,R=r[i]*p2,ax=S*k1,az=R*k2;
            const double a11=p1+s[i]*d*sg*m1,a12=s[i]*d*sg*m2;
            const double a21=r[i]*e*sg*m1,a22=p2+r[i]*e*sg*m2;
            const double u11=k1*a11,u12=k1*a12-ax*hs*f1,u21=k2*a21-az*hr*f2,u22=k2*a22;
            const double vs=S*(1-p1),vr=R*(1-p2),p=p1*k1,q=p2*k2;
            const double xx=ax*(1-p),zz=az*(1-q);
            const double mu=m1*ax+m2*az,sd=sqrt(sq(m1)*xx+sq(m2)*zz);
            const double apps=ax+az, avg=apps>0?mu/apps:1.;
            // In 12 RU units, avg * b_eff = max(0, (580-m)/12 - avg/2).
            const double budget=fmax(0.,(580-m)/12-.5*avg);
            double f=0,df1=0,df2=0;
            if(mu>0 && budget>0){
                double C=sd>0?cdf[i]:(budget>=mu),density=sd>0?pdf[i]*.39894228040143267794:0.;
                double trunc=C*mu+(1-C)*budget-sd*density;
                double dm1=m1*u11+m2*u21, dm2=m1*u12+m2*u22;
                double db1=-m1/12-.5*(dm1-avg*(u11+u21))/apps;
                double db2=-m2/12-.5*(dm2-avg*(u12+u22))/apps;
                // d[n p(1-p)] = (1-2p) d(np) + p^2 dn.
                double ds1=sd>0?(sq(m1)*((1-2*p)*u11+p*p)+sq(m2)*(1-2*q)*u21)/(2*sd):0;
                double ds2=sd>0?(sq(m1)*(1-2*p)*u12+sq(m2)*((1-2*q)*u22+q*q))/(2*sd):0;
                // For positive remaining budget survival contains no starvation term.
                // dE = C dmu + (1-C) db - density dsd.
                if(trunc>0){
                    f=fmin(1.,trunc/mu);
                    df1=((C-f)*dm1+(1-C)*db1-density*ds1)/mu;
                    df2=((C-f)*dm2+(1-C)*db2-density*ds2)/mu;
                }
            }
            double b11=f*u11+ax*df1,b12=f*u12+ax*df2,b21=f*u21+az*df1,b22=f*u22+az*df2;
            // Direction-specific switching uses the pre-death count. The Jacobian
            // includes both d[N/(N+340)] terms when the 13p mechanism is active.
            double q1=a[7]+u*(a[8]-a[7]),q2=a[11]+u*(a[12]-a[11]);
            const double dq1=a[9]+u*(a[10]-a[9])-q1,dq2=a[13]+u*(a[14]-a[13])-q2;
            const double total=s[i]+r[i],recip=1./(340.+total);
            q1+=dq1*total*recip;q2+=dq2*total*recip;
            double L=1-2*q1,M=2*q2,x=f*ax,z=f*az;
            double corr=680.*recip*recip*(dq2*z-dq1*x);
            double i11=a11+L*b11+M*b21+corr,i12=a12+L*b12+M*b22+corr;
            double i21=a11+a21+b11+b21-i11,i22=a12+a22+b12+b22-i12;
            // Keep the conditional hard-budget covariance of route A. Project only
            // at a binding mean budget, never solely because the CDF tail is positive.
            int bind=budget>0 && budget<mu;
            double inv=mu>0?1./mu:0.,scale=bind?-inv:0;
            double fb=fmax(0.,fmin(1.,budget*inv));
            double j11=fb+scale*fb*ax*m1,j12=scale*fb*ax*m2,j21=scale*fb*az*m1,j22=fb+scale*fb*az*m2;
            double g11=L*j11+M*j21,g12=L*j12+M*j22;
            double g21=j11+j21-g11,g22=j12+j22-g12;
            double count=ax+az, H=count>1?fb*(1-fb)*ax*az/(count-1):0.;
            double im=count*inv,l1=(L*m2-M*m1)*im,l2=(m2-m1)*im-l1;
            double sw=2*(x*q1*(1-q1)+z*q2*(1-q2));
            double q11=vs+2*vs*k1*g11+xx*sq(g11)+zz*sq(g12)+H*sq(l1)+sw;
            double q22=vr+2*vr*k2*g22+xx*sq(g21)+zz*sq(g22)+H*sq(l2)+sw;
            double q12=vs*k1*g21+vr*k2*g12+xx*g11*g21+zz*g12*g22+H*l1*l2-sw;
            if(audit && bind){
                double W11=xx*sq(j11)+zz*sq(j12)+H*sq(m2*im);
                double W22=xx*sq(j21)+zz*sq(j22)+H*sq(m1*im);
                double W12=xx*j11*j21+zz*j12*j22-H*m1*m2*sq(im);
                residual=fmax(residual,144*fabs(m1*m1*W11+2*m1*m2*W12+m2*m2*W22));bindings++;
            }
            double g=i11*v[i]+i12*c[i],h=i11*c[i]+i12*w[i];
            w[i]=sq(i21)*v[i]+2*i21*i22*c[i]+sq(i22)*w[i]+q22;
            v[i]=i11*g+i12*h+q11;c[i]=i21*g+i22*h+q12;
            s[i]=S+L*x+M*z;r[i]=R+(1-L)*x+(1-M)*z;
        }
    }
    stats[0]=bindings;stats[1]=residual;
}

// For equally sized integer samples the sum of absolute sorted differences
// equals the sum of absolute cumulative count differences at all unit cuts.
// The first call fills the shared test histograms. Each later call compares
// one candidate using its own whole-trajectory indices. No native RNG here.
int bootstrap_cdf(int rows, int times, int reps, int bins,
                  const int32_t *restrict y, const int64_t *restrict idx,
                  int32_t *restrict test, int64_t *restrict distance) {
    if (rows <= 0 || rows > 65535 || times <= 0 || times > 64 ||
        reps <= 0 || reps > 128 || bins <= 0 || bins > 4096) return 1;
    for (int i = 0; i < times * rows; ++i)
        if (y[i] < 0 || y[i] >= bins) return 1;
    int32_t counts[4096];
    for (int b = 0; b < reps; ++b) {
        const int64_t *ix = idx + b * rows;
        for (int i = 0; i < rows; ++i)
            if (ix[i] < 0 || ix[i] >= rows) return 1;
        int64_t total = 0;
        for (int t = 0; t < times; ++t) {
            int32_t *ref = test + (b * times + t) * bins;
            int32_t *hist = distance ? counts : ref;
            memset(hist, 0, bins * sizeof(*hist));
            const int32_t *column = y + t * rows;
            for (int j = 0; j < rows; ++j) ++hist[column[ix[j]]];
            if (distance) {
                int d = 0;
                for (int v = 0; v < bins; ++v) {
                    d += hist[v] - ref[v];
                    total += d < 0 ? -d : d;
                }
            }
        }
        if (distance) distance[b] = total;
    }
    return 0;
}
