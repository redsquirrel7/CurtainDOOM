/* SPDX-License-Identifier: GPL-2.0-or-later
 * CurtainDOOM: independent 16x16 rendering from Chocolate Doom world state.
 * Included in r_main.c, after the engine's view state and declarations.
 * No changes to world simulation, collision, random state, or native drawing.
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "r_state.h"
#include "doomdata.h"
#include "i_timer.h"

#define CT_N 16
#define CT_FAR 2048.0
#define CT_UNIT(v) ((double)(v) / FRACUNIT)

typedef struct { double t; int line; } ct_hit;
typedef struct { double depth; int surface; unsigned char kind; } ct_cell;
static const unsigned char ct_colors[][3] = {
    {0,0,0}, {255,255,255}, {255,255,0}, {255,0,0}, {0,255,0}
};
static int ct_compare(const void *a, const void *b)
{
    const ct_hit *x = a, *y = b;
    return x->t < y->t ? -1 : x->t > y->t ? 1 : (x->line > y->line) - (x->line < y->line);
}
static double ct_cross(double ax, double ay, double bx, double by)
{ return ax * by - ay * bx; }
static int ct_intersect(double px, double py, double rx, double ry,
                        const line_t *l, double *t)
{
    double ax = CT_UNIT(l->v1->x) - px, ay = CT_UNIT(l->v1->y) - py;
    double sx = CT_UNIT(l->v2->x) - CT_UNIT(l->v1->x);
    double sy = CT_UNIT(l->v2->y) - CT_UNIT(l->v1->y);
    double d = ct_cross(rx, ry, sx, sy), u;
    if (fabs(d) < 1e-8) return 0;
    *t = ct_cross(ax, ay, sx, sy) / d;
    u = ct_cross(ax, ay, rx, ry) / d;
    return *t > 0.01 && *t < CT_FAR && u >= -1e-8 && u <= 1.00000001;
}
static int ct_door(const line_t *l)
{
    if (!l->backsector || !l->frontsector || (l->flags & ML_SECRET)) return 0;
    switch(l->special) {
        case 1: case 26: case 27: case 28: case 31: case 32: case 33:
        case 34: case 117: case 118: return 1;
        default: return 0;
    }
}
static int ct_closed(const line_t *l)
{
    sector_t *a=l->frontsector, *b=l->backsector;
    return a && b && (a->ceilingheight<=a->floorheight || b->ceilingheight<=b->floorheight ||
       a->ceilingheight<=b->floorheight || b->ceilingheight<=a->floorheight);
}
static ct_cell ct_trace(const ct_hit *hits, int count, sector_t *sector,
                        double eye, double slope)
{
    int j;
    double prev = 0;
    ct_cell result = {CT_FAR, -1, 0};
    for (j=0; j<=count; ++j) {
        double next = j<count ? hits[j].t : CT_FAR;
        double f = CT_UNIT(sector->floorheight), c = CT_UNIT(sector->ceilingheight);
        double plane = slope>0 ? (c-eye)/slope : slope<0 ? (f-eye)/slope : CT_FAR+1;
        if (plane >= prev-0.0001 && plane < next-0.0001) {
            result.depth = plane; result.surface = slope>0 ? -2 : -3; return result;
        }
        if (j == count) break;
        {
            line_t *l = &lines[hits[j].line];
            sector_t *other;
            double z = eye + next*slope;
            if (l->frontsector == sector) other = l->backsector;
            else if (l->backsector == sector) other = l->frontsector;
            else continue; /* not a boundary of the current sector */
            if (other == sector) continue;
            if (!other || z <= CT_UNIT(other->floorheight) || z >= CT_UNIT(other->ceilingheight)) {
                result.depth = next; result.surface = hits[j].line;
                result.kind = (ct_closed(l) || ct_door(l)) && !(l->flags & ML_SECRET) ? 2 : 1;
                return result;
            }
            sector = other; prev = next;
        }
    }
    return result;
}
static int ct_bounds(int x, int y) { return x>=0 && x<CT_N && y>=0 && y<CT_N; }
static int ct_edge(const ct_cell *cells, int x, int y)
{
    int i=y*CT_N+x, k;
    const int dx[]={-1,1,0,0}, dy[]={0,0,-1,1};
    for(k=0;k<4;k++) {
        int xx=x+dx[k], yy=y+dy[k];
        if(ct_bounds(xx,yy) && cells[yy*CT_N+xx].surface != cells[i].surface) return 1;
    }
    return 0;
}
static int ct_render(player_t *player, unsigned char *rgb, int filled)
{
    ct_cell cells[CT_N*CT_N];
    unsigned char index[CT_N*CT_N];
    ct_hit *hits;
    double px=CT_UNIT(viewx), py=CT_UNIT(viewy), eye=CT_UNIT(viewz);
    double fx=CT_UNIT(viewcos), fy=CT_UNIT(viewsin);
    sector_t *sector;
    int x,y,i,j,n;
    if (!player || !player->mo || !player->mo->subsector || numlines<=0 || !lines) return 0;
    sector=player->mo->subsector->sector;
    if(!sector) return 0;
    hits=malloc((size_t)numlines*sizeof(*hits));
    if(!hits) return 0;
    for(x=0;x<CT_N;x++) {
        double u=(x+0.5-8.0)/8.0;
        double rx=fx+fy*u, ry=fy-fx*u;
        n=0;
        for(i=0;i<numlines;i++) {
            double t;
            if(ct_intersect(px,py,rx,ry,&lines[i],&t)) {hits[n].t=t; hits[n++].line=i;}
        }
        qsort(hits,(size_t)n,sizeof(*hits),ct_compare);
        for(y=0;y<CT_N;y++) cells[y*CT_N+x]=ct_trace(hits,n,sector,eye,(7.5-y)/10.0);
    }
    free(hits);
    for(y=0;y<CT_N;y++) for(x=0;x<CT_N;x++) {
        i=y*CT_N+x;
        /* A closed portal gets a solid yellow marker. Other walls use edges.
           Near walls need a visible marker even if they fill the entire view. */
        index[i]=cells[i].kind==2 ? 2 : cells[i].kind==1 &&
          (filled || ct_edge(cells,x,y) || (cells[i].depth<64 && y==8)) ? 1 : 0;
    }
    /* Project live actors from the engine's sector lists. Depth test every cell
       against geometry and previously rendered actors. Approximate silhouettes. */
    for(j=0;j<numsectors;j++) {
        mobj_t *m;
        for(m=sectors[j].thinglist;m;m=m->snext) {
            double dx,dy,z,rad,h,forward,right,leftx,rightx,top,bottom;
            unsigned char color;
            if(m==player->mo || m->player) continue;
            if(m->flags & MF_MISSILE) color=3;
            else if((m->flags & MF_SHOOTABLE) && m->health>0) color=3;
            else if(m->flags & MF_SPECIAL) color=4;
            else continue;
            dx=CT_UNIT(m->x)-px; dy=CT_UNIT(m->y)-py;
            forward=dx*fx+dy*fy; right=dx*fy-dy*fx;
            if(forward<2 || forward>CT_FAR) continue;
            z=CT_UNIT(m->z); rad=CT_UNIT(m->radius); h=CT_UNIT(m->height);
            if(rad<8) rad=8;
            if(h<12) h=12;
            leftx=8+8*(right-rad)/forward; rightx=8+8*(right+rad)/forward;
            top=8-10*(z+h-eye)/forward; bottom=8-10*(z-eye)/forward;
            if(rightx<0 || leftx>=16 || bottom<0 || top>=16) continue;
            /* At least one LED for a small, distant object. */
            if(rightx-leftx<1) {double mid=(leftx+rightx)/2;leftx=mid-.5;rightx=mid+.5;}
            if(bottom-top<1) {double mid=(top+bottom)/2;top=mid-.5;bottom=mid+.5;}
            for(y=0;y<CT_N;y++) for(x=0;x<CT_N;x++) {
                i=y*CT_N+x;
                if(x+.5>=leftx && x+.5<=rightx && y+.5>=top && y+.5<=bottom && forward<cells[i].depth) {
                    index[i]=color; cells[i].depth=forward;
                }
            }
        }
    }
    /* Tiny aiming indicator, do not cover an object at the center. */
    if(index[8*16+7]==0) index[8*16+7]=1;
    if(index[8*16+8]==0) index[8*16+8]=1;
    for(i=0;i<CT_N*CT_N;i++) memcpy(rgb+3*i,ct_colors[index[i]],3);
    return 1;
}
/* Keep overlay colors within the existing five-color wire palette. */
static void ct_pixel(unsigned char *rgb,int x,int y,int color)
{ if(ct_bounds(x,y)) memcpy(rgb+3*(y*16+x),ct_colors[color],3); }
static int ct_bar(int current,int maximum,int width)
{
    if(current<=0 || maximum<=0) return 0;
    if(current>=maximum) return width;
    return (int)ceil((double)current*width/maximum);
}
static void ct_hud(player_t *player,unsigned char *rgb,int mapmode)
{
    int x,y,health=player->health,ammo=0,capacity=0,weapon=(int)player->readyweapon;
    int hc=health<=25?3:health<=50?2:4;
    int h=ct_bar(health,100,10), a=0;
    if(weapon>=0 && weapon<NUMWEAPONS) {
        int type=(int)weaponinfo[weapon].ammo;
        if(type>=0 && type<NUMAMMO) {ammo=player->ammo[type]; capacity=player->maxammo[type];}
    }
    a=ct_bar(ammo,capacity,5);
    for(x=0;x<16;x++) ct_pixel(rgb,x,15,x<10 ? (x<h?hc:0) : x==10 ? 0 : x-11<a ? 1:0);
    /* Four small red side markers, never a full-screen flash. */
    if(player->damagecount>0) for(y=5;y<=10;y++) {
        if(y==5 || y==10) {ct_pixel(rgb,0,y,3);ct_pixel(rgb,15,y,3);}
    }
    if(!mapmode && health>0) {
        /* A minimal weapon shape, light from actual gun blasts, not input guesses. */
        int wide=weapon==2 || weapon==3 || weapon==4 || weapon==5 || weapon==6 || weapon==8;
        ct_pixel(rgb,7,14,1); ct_pixel(rgb,8,14,1);
        if(wide) {ct_pixel(rgb,6,14,1);ct_pixel(rgb,9,14,1);}
        ct_pixel(rgb,7,13,1);ct_pixel(rgb,8,13,1);
        if(player->extralight>0) {ct_pixel(rgb,7,12,2);ct_pixel(rgb,8,12,2);}
    }
}
/* Player-up map, 32 world units per LED, with only discovered non-hidden walls.
   Sample distance to the clipped line segment instead of walking an unbounded map line. */
static int ct_map_render(player_t *player,unsigned char *rgb)
{
    int i,x,y;
    double px,py,angle,fx,fy;
    if(!player || !player->mo || !lines) return 0;
    px=CT_UNIT(player->mo->x);py=CT_UNIT(player->mo->y);
    angle=(double)(uint32_t)player->mo->angle*(6.283185307179586/4294967296.0);
    fx=cos(angle);fy=sin(angle);
    memset(rgb,0,768);
    for(i=0;i<numlines;i++) {
        line_t *l=&lines[i];
        double ax,ay,bx,by,dx,dy,den;
        int color;
        if(!(l->flags&ML_MAPPED) || (l->flags&ML_DONTDRAW)) continue;
        if(!l->frontsector || !l->backsector || (l->flags&ML_SECRET)) color=1;
        else if(ct_closed(l) || ct_door(l)) color=2;
        else if(l->frontsector->floorheight!=l->backsector->floorheight ||
                l->frontsector->ceilingheight!=l->backsector->ceilingheight) color=1;
        else continue;
        dx=CT_UNIT(l->v1->x)-px;dy=CT_UNIT(l->v1->y)-py;
        ax=7.5+(dx*fy-dy*fx)/32;ay=7.5-(dx*fx+dy*fy)/32;
        dx=CT_UNIT(l->v2->x)-px;dy=CT_UNIT(l->v2->y)-py;
        bx=7.5+(dx*fy-dy*fx)/32;by=7.5-(dx*fx+dy*fy)/32;
        if(fmax(ax,bx)<-.7 || fmin(ax,bx)>15.7 || fmax(ay,by)<-.7 || fmin(ay,by)>14.7) continue;
        dx=bx-ax;dy=by-ay;den=dx*dx+dy*dy;
        for(y=0;y<15;y++) for(x=0;x<16;x++) {
            double t=den>0?((x-ax)*dx+(y-ay)*dy)/den:0;
            double ex,ey;
            if(t<0)t=0;
            if(t>1)t=1;
            ex=x-(ax+t*dx);ey=y-(ay+t*dy);
            if(ex*ex+ey*ey<=.49) {
                /* Preserve yellow door markers when walls overlap them. */
                unsigned char *p=rgb+3*(y*16+x);
                if(color==2 || memcmp(p,ct_colors[2],3)) ct_pixel(rgb,x,y,color);
            }
        }
    }
    ct_pixel(rgb,7,8,4);ct_pixel(rgb,8,8,4);ct_pixel(rgb,7,7,4);ct_pixel(rgb,8,7,4);
    ct_pixel(rgb,7,6,4);ct_pixel(rgb,8,6,4);
    ct_hud(player,rgb,1);
    return 1;
}
static void ct_export(player_t *player,int mapmode)

{
    static unsigned int last;
    static int first=1, warned=0, lastmap=-1, have_previous=0;
    static unsigned char previous[768];
    const char *path=getenv("CURTAIN_DOOM_FRAME"), *mode;
    unsigned int now;
    unsigned char rgb[CT_N*CT_N*3];
    char tmp[4096];
    FILE *out;
    int ok;
    if(!path || !*path) return;
    now=(unsigned int)I_GetTimeMS();
    if(!first && lastmap==mapmode && now-last<83) return; /* at most ~12 frames/s, independent of game logic */
    first=0; last=now; lastmap=mapmode;
    mode=getenv("CURTAIN_DOOM_STYLE");
    if(mapmode) {if(!ct_map_render(player,rgb)) return;}
    else {
        if(!ct_render(player,rgb,mode && strcmp(mode,"solid")==0)) return;
        if(!getenv("CURTAIN_DOOM_NO_HUD")) ct_hud(player,rgb,0);
    }
    if(have_previous && !memcmp(previous,rgb,sizeof(rgb))) return;
    if(snprintf(tmp,sizeof(tmp),"%s.tmp",path)>=(int)sizeof(tmp)) return;
    out=fopen(tmp,"wb");
    if(out) {
        ok=fwrite(rgb,1,sizeof(rgb),out)==sizeof(rgb);
        if(fclose(out)!=0) ok=0;
        if(ok && rename(tmp,path)==0) {memcpy(previous,rgb,sizeof(rgb));have_previous=1;return;}
        remove(tmp);
    }
    if(!warned) {fprintf(stderr,"CurtainDOOM: frame export failed\n");warned=1;}
}

static void CT_ExportFrame(player_t *player) { ct_export(player,0); }
void CT_ExportMap(player_t *player) { ct_export(player,1); }
