#ifndef _WASS_GLOBAL_H_
#define _WASS_GLOBAL_H_

#define WASS_VERSION   ("1.26_heads/master-0-g2ad2737")
#define WASS_BUILD_ENV ("Linux-6.11.0-17-generic - GNU")
#define WASS_OCV_VERSION ("4.6.0")
#define WASS_BUILD_TYPE ("Release")


#include <string>
#include <iostream>

namespace WASS
{
    inline void exe_name_to_stdout( std::string name )
    {
        std::cout << name << "  v. " << WASS_VERSION << std::endl;
        std::cout << "----------------------------------------------"  << std::endl;
        std::cout << " ["  << WASS_BUILD_TYPE << "] " << WASS_BUILD_ENV << ", OpenCV " << WASS_OCV_VERSION << std::endl << std::endl;
    }

}

#endif
