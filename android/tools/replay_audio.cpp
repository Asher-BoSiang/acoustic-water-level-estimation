#include "estimator.h"
#include <fstream>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <string>

int replay(int argc,const std::vector<std::filesystem::path>& argv) {
    if(argc!=4){std::cerr<<"Usage: replay_audio input_s16le_48000.pcm Cylinder|Tapered output.csv\n";return 2;}
    const std::string type=argv[2].string();
    if(type!="Cylinder"&&type!="Tapered"){std::cerr<<"Unknown cup type\n";return 2;}
    std::ifstream input(argv[1],std::ios::binary);
    std::ofstream csv(argv[3]);
    if(!input||!csv){std::cerr<<"Cannot open input/output\n";return 2;}
    Estimator estimator(48000,.05,type=="Tapered");
    const char* states[]={"Background","Waiting","Calibrating","Tracking","Recalibrating","Predicted","Uncertain"};
    csv<<"audio_time_s,status,estimated_percent,rate_pps,pitch_hz,completion_event,completion_latched,native_processing_ms,wall_time_ms,water_height_fraction\n";
    csv<<std::setprecision(10);
    bool complete=false;
    unsigned char bytes[2];
    while(input.read(reinterpret_cast<char*>(bytes),2)) {
        int16_t sample=static_cast<int16_t>(uint16_t(bytes[0])|(uint16_t(bytes[1])<<8));
        auto row=estimator.push(sample);
        if(!row)continue;
        bool event=!complete&&row->status==Status::Tracking&&row->percent&&*row->percent>=90;
        complete=complete||event;
        csv<<row->time<<','<<states[static_cast<int>(row->status)]<<',';
        if(row->percent)csv<<*row->percent;
        csv<<',';if(row->rate)csv<<*row->rate;
        csv<<',';if(row->pitch)csv<<*row->pitch;
        csv<<','<<event<<','<<complete<<",,,";
        if(row->waterHeightFraction)csv<<*row->waterHeightFraction;
        else if(row->percent)csv<<*row->percent/100;
        csv<<'\n';
    }
    return input.bad()||!csv?1:0;
}

#ifdef _WIN32
int wmain(int argc,wchar_t** argv) {
#else
int main(int argc,char** argv) {
#endif
    std::vector<std::filesystem::path> paths;
    for(int i=0;i<argc;i++)paths.emplace_back(argv[i]);
    return replay(argc,paths);
}
