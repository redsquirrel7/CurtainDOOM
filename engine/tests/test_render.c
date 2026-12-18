#include <stdlib.h>
#include <math.h>
#include <assert.h>
#include <stdio.h>
#define FRACUNIT 65536
#define MF_SHOOTABLE 4
#define MF_SPECIAL 1
#define MF_MISSILE 65536
#define F(x) ((x)*FRACUNIT)
typedef struct mobj_s mobj_t;
typedef struct {int floorheight,ceilingheight; mobj_t *thinglist;} sector_t;
typedef struct {sector_t *sector;} subsector_t;
struct mobj_s {int x,y,z,radius,height,flags,health; unsigned int angle; void *player; subsector_t *subsector; mobj_t *snext;};
#define NUMWEAPONS 9
#define NUMAMMO 4
static struct {int ammo;} weaponinfo[NUMWEAPONS];
typedef struct {mobj_t *mo;int health,readyweapon,ammo[NUMAMMO],maxammo[NUMAMMO],damagecount,extralight;} player_t;
typedef struct {int x,y;} vertex_t;
typedef struct {vertex_t *v1,*v2;sector_t *frontsector,*backsector; int flags,special;} line_t;
static sector_t room[2]; static sector_t *sectors=room; static int numsectors=2;
static vertex_t vertices[6]; static line_t map[7]; static line_t *lines=map; static int numlines=7;
static int viewx=0,viewy=0,viewz=F(41),viewcos=FRACUNIT,viewsin=0;
int I_GetTimeMS(void){return 100;}
#include "../curtain_render.inc"
static int count(unsigned char *rgb,int color){int i,n=0;for(i=0;i<256;i++) if(!memcmp(rgb+3*i,ct_colors[color],3))n++;return n;}
int main(void){
    unsigned char rgb[768]; int i;
    subsector_t ss={&room[0]}; mobj_t player_m={0}, monster={0}, pickup={0}; player_t player={.mo=&player_m,.health=100,.readyweapon=1,.ammo={50},.maxammo={100}};
    player_m.subsector=&ss; room[0].ceilingheight=F(128); room[1].ceilingheight=F(128);
    /* Rectangular room to x=128, adjoining room to x=256. */
    vertices[0]=(vertex_t){F(-128),F(-128)}; vertices[1]=(vertex_t){F(128),F(-128)};
    vertices[2]=(vertex_t){F(128),F(128)}; vertices[3]=(vertex_t){F(-128),F(128)};
    vertices[4]=(vertex_t){F(256),F(-128)}; vertices[5]=(vertex_t){F(256),F(128)};
    map[0]=(line_t){vertices,vertices+1,room,NULL,0,0};map[1]=(line_t){vertices+1,vertices+2,room,room+1,0,0};
    map[2]=(line_t){vertices+2,vertices+3,room,NULL,0,0};map[3]=(line_t){vertices+3,vertices,room,NULL,0,0};
    map[4]=(line_t){vertices+1,vertices+4,room+1,NULL,0,0};map[5]=(line_t){vertices+4,vertices+5,room+1,NULL,0,0};
    map[6]=(line_t){vertices+5,vertices+2,room+1,NULL,0,0};
    monster.x=F(192); monster.radius=F(20);monster.height=F(56);monster.flags=MF_SHOOTABLE;monster.health=20;
    room[1].thinglist=&monster;
    assert(ct_render(&player,rgb,0)); assert(count(rgb,3)>0);assert(count(rgb,1)>0);assert(count(rgb,0)>0);
    room[1].ceilingheight=0; assert(ct_render(&player,rgb,0));assert(count(rgb,3)==0);assert(count(rgb,2)>0);
    room[1].ceilingheight=F(128);pickup.x=F(64);pickup.y=F(32);pickup.radius=F(16);pickup.height=F(16);pickup.flags=MF_SPECIAL;
    room[0].thinglist=&pickup; assert(ct_render(&player,rgb,1));assert(count(rgb,4)>0);
    for(i=0;i<256;i++){int k,ok=0;for(k=0;k<5;k++)if(!memcmp(rgb+3*i,ct_colors[k],3))ok=1;assert(ok);}
    ct_hud(&player,rgb,0); assert(!memcmp(rgb+3*240,ct_colors[4],3));
    assert(!memcmp(rgb+3*251,ct_colors[1],3));
    player.health=20;player.damagecount=5;player.extralight=1;
    ct_hud(&player,rgb,0);assert(!memcmp(rgb+3*240,ct_colors[3],3));
    assert(!memcmp(rgb+3*(5*16),ct_colors[3],3));assert(!memcmp(rgb+3*(12*16+7),ct_colors[2],3));
    assert(ct_map_render(&player,rgb)); /* no mapped walls */
    assert(count(rgb,1)==3); /* three ammo LEDs, no walls */
    map[0].flags=ML_MAPPED;map[1].flags=ML_MAPPED;map[1].special=1;
    assert(ct_map_render(&player,rgb));assert(count(rgb,1)>3);assert(count(rgb,2)>0);
    map[1].flags=ML_MAPPED|ML_SECRET;assert(ct_map_render(&player,rgb));assert(count(rgb,2)==0);
    map[0].flags=ML_MAPPED|ML_DONTDRAW;map[1].flags=ML_MAPPED|ML_DONTDRAW;
    assert(ct_map_render(&player,rgb));assert(count(rgb,1)==3);
    assert(ct_bar(0,100,10)==0 && ct_bar(150,100,10)==10 && ct_bar(1,100,10)==1);
    CT_ExportFrame(&player); /* no env means no disk output */
    puts("native geometry, HUD, muzzle feedback, damage, and discovered automap tests passed");return 0;
}
